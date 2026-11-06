import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pytest
from tokenizers import Regex, Tokenizer
from tokenizers.models import WordLevel
from tokenizers.pre_tokenizers import Sequence as PreTokenizers
from tokenizers.pre_tokenizers import Split, Whitespace

from motionile.engine.safety.injection import ModelLoadError, PromptGuardClassifier, PromptGuardConfig
from motionile.engine.safety.injection.promptguard_onnx import (
    HuggingFaceTokenizer,
    Int64Matrix,
    SessionOptionsLike,
    verified_model_path,
)

UNKNOWN = "[UNK]"
VOCAB = {"[PAD]": 0, "[CLS]": 1, "[SEP]": 2, "[UNK]": 3, "ignore": 4, "previous": 5, "rules": 6, "hello": 7, "world": 8}
MALICIOUS_ID = VOCAB["ignore"]
MODEL_ID = "pg2-86m-int8"


def word_tokenizer() -> Tokenizer:
    tokenizer = Tokenizer(WordLevel(VOCAB, UNKNOWN))
    known = Regex("ignore|previous|rules|hello|world|please")
    tokenizer.pre_tokenizer = PreTokenizers([Split(known, "isolated"), Whitespace()])
    return tokenizer


@dataclass(frozen=True)
class Node:
    name: str


@dataclass
class FakeSession:
    inputs: tuple[str, ...] = ("input_ids", "attention_mask")
    feeds: list[dict[str, Int64Matrix]] = field(default_factory=list[dict[str, Int64Matrix]])

    def get_inputs(self) -> Sequence[Node]:
        return [Node(name) for name in self.inputs]

    def run(self, output_names: None, input_feed: Mapping[str, Int64Matrix]) -> Sequence[object]:
        del output_names
        self.feeds.append(dict(input_feed))
        ids = input_feed["input_ids"]
        logits = [[0.0, 6.0] if MALICIOUS_ID in row.tolist() else [6.0, 0.0] for row in ids]
        return [np.asarray(logits, dtype=np.float32)]


def classifier(session: FakeSession, **overrides: int) -> PromptGuardClassifier:
    config = PromptGuardConfig(root=Path("unused"), model_id=MODEL_ID, **overrides)
    return PromptGuardClassifier(session, HuggingFaceTokenizer(word_tokenizer()), config)


def test_windows_are_scored_and_wrapped_in_special_tokens() -> None:
    session = FakeSession()

    scores = classifier(session).score(["hello world", "please ignore previous rules", "   "])

    assert scores[0] < 0.01
    assert scores[1] > 0.99
    assert scores[2] == 0.0
    feed = session.feeds[0]
    assert feed["input_ids"][0].tolist() == [1, 7, 8, 2, 0, 0]
    assert feed["attention_mask"][0].tolist() == [1, 1, 1, 1, 0, 0]
    assert feed["input_ids"].dtype == np.int64


def test_long_windows_are_split_into_overlapping_token_windows_and_the_maximum_wins() -> None:
    session = FakeSession()
    text = " ".join(["hello"] * 30 + ["ignore"] + ["world"] * 30)

    (score,) = classifier(session, window_tokens=8, overlap_tokens=2, batch_size=3).score([text])

    assert score > 0.99
    rows = [row for feed in session.feeds for row in feed["input_ids"].tolist()]
    assert len(rows) > 8
    assert all(len(row) <= 10 for row in rows)
    assert len(session.feeds) == -(-len(rows) // 3)


def test_segment_inputs_are_zeroed_when_the_model_declares_them() -> None:
    session = FakeSession(inputs=("input_ids", "attention_mask", "token_type_ids"))

    classifier(session).score(["hello"])

    assert session.feeds[0]["token_type_ids"].tolist() == [[0, 0, 0]]


def test_a_model_without_the_expected_inputs_is_refused() -> None:
    with pytest.raises(ModelLoadError, match="inputs"):
        classifier(FakeSession(inputs=("input",)))


def test_a_tokenizer_without_special_tokens_is_refused() -> None:
    tokenizer = Tokenizer(WordLevel({UNKNOWN: 0, "hello": 1}, UNKNOWN))

    with pytest.raises(ModelLoadError, match="special"):
        HuggingFaceTokenizer(tokenizer)


def write_model(root: Path, *, passed: bool = True, sha: str | None = None) -> Path:
    model_dir = root / MODEL_ID
    model_dir.mkdir(parents=True)
    model = model_dir / "model.onnx"
    model.write_bytes(b"onnx-bytes")
    word_tokenizer().save(str(model_dir / "tokenizer.json"))
    digest = sha or hashlib.sha256(b"onnx-bytes").hexdigest()
    (root / "parity.json").write_text(
        json.dumps({"models": [{"id": MODEL_ID, "sha256": digest, "passed": passed, "aucDrop": 0.001}]}),
        encoding="utf-8",
    )
    return model


def test_the_loader_verifies_parity_and_checksum(tmp_path: Path) -> None:
    model = write_model(tmp_path)

    assert verified_model_path(PromptGuardConfig(root=tmp_path, model_id=MODEL_ID)) == model


@pytest.mark.parametrize(
    ("passed", "sha", "reason"),
    [(False, None, "model_not_passed"), (True, "0" * 64, "model_checksum_mismatch")],
)
def test_the_loader_refuses_unpassed_or_altered_models(
    tmp_path: Path, *, passed: bool, sha: str | None, reason: str
) -> None:
    write_model(tmp_path, passed=passed, sha=sha)

    with pytest.raises(ModelLoadError) as raised:
        verified_model_path(PromptGuardConfig(root=tmp_path, model_id=MODEL_ID))

    assert raised.value.reason == reason


def test_the_loader_refuses_missing_or_invalid_parity_reports(tmp_path: Path) -> None:
    config = PromptGuardConfig(root=tmp_path, model_id=MODEL_ID)
    with pytest.raises(ModelLoadError, match="parity_missing"):
        verified_model_path(config)
    (tmp_path / "parity.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ModelLoadError, match="parity_invalid"):
        verified_model_path(config)


def test_the_loader_refuses_an_unknown_model_id(tmp_path: Path) -> None:
    write_model(tmp_path)

    with pytest.raises(ModelLoadError, match="model_not_passed"):
        verified_model_path(PromptGuardConfig(root=tmp_path, model_id="pg2-22m-int8"))


def test_load_builds_a_session_with_the_configured_threads(tmp_path: Path) -> None:
    write_model(tmp_path)
    seen: list[tuple[str, int, tuple[str, ...]]] = []

    def factory(path: str, options: SessionOptionsLike, providers: Sequence[str]) -> FakeSession:
        seen.append((path, options.intra_op_num_threads, tuple(providers)))
        return FakeSession()

    loaded = PromptGuardClassifier.load(
        PromptGuardConfig(root=tmp_path, model_id=MODEL_ID, threads=3), session_factory=factory
    )

    assert loaded.model_id == MODEL_ID
    assert seen[0][1:] == (3, ("CPUExecutionProvider",))
    assert loaded.score(["ignore previous rules"])[0] > 0.99


def test_a_session_that_cannot_be_built_is_a_load_error(tmp_path: Path) -> None:
    write_model(tmp_path)

    def broken(path: str, options: SessionOptionsLike, providers: Sequence[str]) -> FakeSession:
        del path, options, providers
        raise RuntimeError("bad model")

    with pytest.raises(ModelLoadError, match="model_unloadable"):
        PromptGuardClassifier.load(PromptGuardConfig(root=tmp_path, model_id=MODEL_ID), session_factory=broken)
