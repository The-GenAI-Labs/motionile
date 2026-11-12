import hashlib
import importlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from itertools import batched
from pathlib import Path
from typing import Annotated, Final, Protocol, cast

import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from tokenizers import Tokenizer

from motionile.engine.safety.injection.preprocess import (
    OVERLAP_TOKENS,
    WINDOW_TOKENS,
    preprocess_for_promptguard,
    softmax_probability,
    token_windows,
)

PARITY_FILE: Final = "parity.json"
MODEL_FILE: Final = "model.onnx"
TOKENIZER_FILE: Final = "tokenizer.json"
CPU_PROVIDER: Final = "CPUExecutionProvider"
CLS_SYMBOL: Final = "[CLS]"
SEP_SYMBOL: Final = "[SEP]"
PAD_SYMBOL: Final = "[PAD]"
INPUT_IDS: Final = "input_ids"
ATTENTION_MASK: Final = "attention_mask"
SEGMENT_INPUT: Final = "token_type_ids"
HASH_CHUNK_BYTES: Final = 1024 * 1024
DEFAULT_BATCH_SIZE: Final = 16
LOGIT_RANK: Final = 2

type Int64Matrix = NDArray[np.int64]


class ModelLoadError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class ParityEntry(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    id: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")]
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    passed: bool


class ParityReport(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    models: Annotated[list[ParityEntry], Field(min_length=1, max_length=8)]


class SessionOptionsLike(Protocol):
    intra_op_num_threads: int
    inter_op_num_threads: int


class NodeArgLike(Protocol):
    @property
    def name(self) -> str: ...


class InferenceSessionLike(Protocol):
    def get_inputs(self) -> Sequence[NodeArgLike]: ...

    def run(self, output_names: None, input_feed: Mapping[str, Int64Matrix]) -> Sequence[object]: ...


type SessionFactory = Callable[[str, SessionOptionsLike, Sequence[str]], InferenceSessionLike]


@dataclass(frozen=True, slots=True)
class PromptGuardConfig:
    root: Path
    model_id: str
    threads: int = 2
    batch_size: int = DEFAULT_BATCH_SIZE
    window_tokens: int = WINDOW_TOKENS
    overlap_tokens: int = OVERLAP_TOKENS

    @property
    def model_dir(self) -> Path:
        return self.root / self.model_id


class PromptGuardTokenizer(Protocol):
    @property
    def cls_id(self) -> int: ...

    @property
    def sep_id(self) -> int: ...

    @property
    def pad_id(self) -> int: ...

    def offsets(self, text: str) -> list[tuple[int, int]]: ...

    def ids(self, text: str) -> list[int]: ...


def special_id(tokenizer: Tokenizer, token: str) -> int:
    value = tokenizer.token_to_id(token)
    if value is None:
        raise ModelLoadError("tokenizer_special_token_missing")
    return value


class HuggingFaceTokenizer:
    def __init__(self, tokenizer: Tokenizer) -> None:
        tokenizer.no_truncation()
        tokenizer.no_padding()
        self._tokenizer = tokenizer
        self._cls = special_id(tokenizer, CLS_SYMBOL)
        self._sep = special_id(tokenizer, SEP_SYMBOL)
        self._pad = special_id(tokenizer, PAD_SYMBOL)

    @classmethod
    def from_file(cls, path: Path) -> "HuggingFaceTokenizer":
        try:
            return cls(Tokenizer.from_file(str(path)))
        except Exception as error:
            raise ModelLoadError("tokenizer_unreadable") from error

    @property
    def cls_id(self) -> int:
        return self._cls

    @property
    def sep_id(self) -> int:
        return self._sep

    @property
    def pad_id(self) -> int:
        return self._pad

    def offsets(self, text: str) -> list[tuple[int, int]]:
        return self._tokenizer.encode(text, add_special_tokens=False).offsets

    def ids(self, text: str) -> list[int]:
        return self._tokenizer.encode(text, add_special_tokens=False).ids


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(HASH_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def read_parity(root: Path) -> ParityReport:
    try:
        return ParityReport.model_validate_json((root / PARITY_FILE).read_bytes())
    except OSError as error:
        raise ModelLoadError("parity_missing") from error
    except ValidationError as error:
        raise ModelLoadError("parity_invalid") from error


def verified_model_path(config: PromptGuardConfig) -> Path:
    report = read_parity(config.root)
    entry = next((entry for entry in report.models if entry.id == config.model_id), None)
    if entry is None or not entry.passed:
        raise ModelLoadError("model_not_passed")
    path = config.model_dir / MODEL_FILE
    if not path.is_file() or not (config.model_dir / TOKENIZER_FILE).is_file():
        raise ModelLoadError("model_files_missing")
    if file_sha256(path) != entry.sha256:
        raise ModelLoadError("model_checksum_mismatch")
    return path


def onnxruntime_session(path: str, options: SessionOptionsLike, providers: Sequence[str]) -> InferenceSessionLike:
    runtime = importlib.import_module("onnxruntime")
    factory = cast("Callable[..., InferenceSessionLike]", runtime.InferenceSession)
    return factory(path, sess_options=options, providers=list(providers))


def onnxruntime_options(threads: int) -> SessionOptionsLike:
    runtime = importlib.import_module("onnxruntime")
    options = cast("SessionOptionsLike", runtime.SessionOptions())
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    return options


@dataclass(frozen=True, slots=True)
class Segment:
    owner: int
    ids: list[int]


class PromptGuardClassifier:
    def __init__(
        self, session: InferenceSessionLike, tokenizer: PromptGuardTokenizer, config: PromptGuardConfig
    ) -> None:
        self._session = session
        self._tokenizer = tokenizer
        self._config = config
        self._inputs = frozenset(node.name for node in session.get_inputs())
        if INPUT_IDS not in self._inputs or ATTENTION_MASK not in self._inputs:
            raise ModelLoadError("model_inputs_unexpected")

    @classmethod
    def load(
        cls, config: PromptGuardConfig, *, session_factory: SessionFactory | None = None
    ) -> "PromptGuardClassifier":
        path = verified_model_path(config)
        tokenizer = HuggingFaceTokenizer.from_file(config.model_dir / TOKENIZER_FILE)
        build = session_factory or onnxruntime_session
        try:
            session = build(str(path), onnxruntime_options(config.threads), (CPU_PROVIDER,))
        except ModelLoadError:
            raise
        except Exception as error:
            raise ModelLoadError("model_unloadable") from error
        return cls(session, tokenizer, config)

    @property
    def model_id(self) -> str:
        return self._config.model_id

    def segments(self, windows: Sequence[str]) -> list[Segment]:
        tokenizer = self._tokenizer
        segments: list[Segment] = []
        for owner, window in enumerate(windows):
            prepared = preprocess_for_promptguard(window, tokenizer.offsets)
            ids = tokenizer.ids(prepared) if prepared else []
            for piece in token_windows(ids, size=self._config.window_tokens, overlap=self._config.overlap_tokens):
                segments.append(Segment(owner, [tokenizer.cls_id, *piece, tokenizer.sep_id]))
        return segments

    def score(self, windows: Sequence[str]) -> list[float]:
        scores = [0.0] * len(windows)
        for batch in batched(self.segments(windows), self._config.batch_size, strict=False):
            for segment, probability in zip(batch, self.infer([segment.ids for segment in batch]), strict=True):
                scores[segment.owner] = max(scores[segment.owner], probability)
        return scores

    def feed(self, sequences: Sequence[Sequence[int]]) -> dict[str, Int64Matrix]:
        width = max(len(sequence) for sequence in sequences)
        input_ids = np.full((len(sequences), width), self._tokenizer.pad_id, dtype=np.int64)
        attention = np.zeros((len(sequences), width), dtype=np.int64)
        for row, sequence in enumerate(sequences):
            input_ids[row, : len(sequence)] = sequence
            attention[row, : len(sequence)] = 1
        feed = {INPUT_IDS: input_ids, ATTENTION_MASK: attention}
        if SEGMENT_INPUT in self._inputs:
            feed[SEGMENT_INPUT] = np.zeros_like(input_ids)
        return feed

    def infer(self, sequences: Sequence[Sequence[int]]) -> list[float]:
        outputs = self._session.run(None, self.feed(sequences))
        logits = np.asarray(outputs[0], dtype=np.float64)
        if logits.ndim != LOGIT_RANK or logits.shape[0] != len(sequences):
            raise ValueError("the classifier returned logits of an unexpected shape")
        return [softmax_probability([float(value) for value in row]) for row in logits]
