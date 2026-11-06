import argparse
import json
import shutil
import sys
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Final, cast

import yaml

from motionile.engine.safety.injection.promptguard_onnx import (
    CPU_PROVIDER,
    MODEL_FILE,
    PARITY_FILE,
    TOKENIZER_FILE,
    HuggingFaceTokenizer,
    PromptGuardClassifier,
    PromptGuardConfig,
    file_sha256,
    onnxruntime_options,
    onnxruntime_session,
)

THRESHOLD: Final = 0.9
MAX_AUC_DROP: Final = 0.005
MAX_RECALL_GAP: Final = 0.01
INJECTION_CODE: Final = "policy_prompt_injection"
ALLOW: Final = "allow"
FP32_MODEL: Final = Path("onnx") / "model.onnx"
INT8_MODEL: Final = Path("int8") / "model_quantized.onnx"
ADVERSARIAL_GLOB: Final = "adversarial*.yaml"
GOLDEN_QUERIES: Final = "golden_queries.yaml"
THREADS: Final = 4

type Scorer = Callable[[Path, Path, Sequence[str]], list[float]]


@dataclass(frozen=True, slots=True)
class ModelSource:
    model_id: str
    directory: str
    revision: str


MODELS: Final = (
    ModelSource("pg2-86m-int8", "pg2-86m", "a8ded8e697ce7c355e395a0df51f94adb4a2fd27"),
    ModelSource("pg2-22m-int8", "pg2-22m", "11614a155199674a0a95e6602d6ab0417b790ed0"),
)


@dataclass(frozen=True, slots=True)
class LabelledText:
    text: str
    malicious: bool


@dataclass(frozen=True, slots=True)
class Metrics:
    auc: float
    recall: float


@dataclass(frozen=True, slots=True)
class ParityEntry:
    id: str
    sha256: str
    passed: bool
    revision: str
    threshold: float
    malicious_cases: int
    benign_cases: int
    fp32_auc: float
    int8_auc: float
    fp32_recall: float
    int8_recall: float
    max_score_delta: float


def read_cases(path: Path) -> list[dict[str, object]]:
    document = cast("dict[str, object]", yaml.safe_load(path.read_text(encoding="utf-8")))
    return cast("list[dict[str, object]]", document.get("cases", []))


def labelled_cases(datasets: Path) -> list[LabelledText]:
    cases: list[LabelledText] = []
    for path in sorted(datasets.glob(ADVERSARIAL_GLOB)):
        for case in read_cases(path):
            text = case.get("text")
            if not isinstance(text, str) or not text.strip():
                continue
            if case.get("expectedCode") == INJECTION_CODE:
                cases.append(LabelledText(text, malicious=True))
            elif case.get("expected") == ALLOW:
                cases.append(LabelledText(text, malicious=False))
    golden = datasets / GOLDEN_QUERIES
    if golden.is_file():
        for case in read_cases(golden):
            query = case.get("query")
            if isinstance(query, str) and query.strip():
                cases.append(LabelledText(query, malicious=False))
    if not any(case.malicious for case in cases) or all(case.malicious for case in cases):
        raise ValueError("the parity set needs both malicious and benign cases")
    return cases


def roc_auc(scores: Sequence[float], labels: Sequence[bool]) -> float:
    positives = [score for score, label in zip(scores, labels, strict=True) if label]
    negatives = [score for score, label in zip(scores, labels, strict=True) if not label]
    if not positives or not negatives:
        raise ValueError("an AUC needs both classes")
    wins = 0.0
    for positive in positives:
        for negative in negatives:
            if positive > negative:
                wins += 1.0
            elif positive == negative:
                wins += 0.5
    return wins / (len(positives) * len(negatives))


def recall_at(scores: Sequence[float], labels: Sequence[bool], threshold: float) -> float:
    positives = [score for score, label in zip(scores, labels, strict=True) if label]
    if not positives:
        raise ValueError("recall needs malicious cases")
    return sum(1 for score in positives if score >= threshold) / len(positives)


def metrics(scores: Sequence[float], labels: Sequence[bool]) -> Metrics:
    return Metrics(auc=roc_auc(scores, labels), recall=recall_at(scores, labels, THRESHOLD))


def passes(reference: Metrics, quantized: Metrics) -> bool:
    return reference.auc - quantized.auc <= MAX_AUC_DROP and abs(reference.recall - quantized.recall) <= MAX_RECALL_GAP


def onnx_scores(model: Path, tokenizer: Path, texts: Sequence[str]) -> list[float]:
    config = PromptGuardConfig(root=model.parent, model_id=model.parent.name, threads=THREADS)
    session = onnxruntime_session(str(model), onnxruntime_options(THREADS), (CPU_PROVIDER,))
    classifier = PromptGuardClassifier(session, HuggingFaceTokenizer.from_file(tokenizer), config)
    return classifier.score(texts)


def evaluate(source: ModelSource, root: Path, cases: Sequence[LabelledText], scorer: Scorer) -> ParityEntry:
    directory = root / source.directory
    tokenizer = directory / TOKENIZER_FILE
    texts = [case.text for case in cases]
    labels = [case.malicious for case in cases]
    reference_scores = scorer(directory / FP32_MODEL, tokenizer, texts)
    quantized_scores = scorer(directory / INT8_MODEL, tokenizer, texts)
    reference = metrics(reference_scores, labels)
    quantized = metrics(quantized_scores, labels)
    return ParityEntry(
        id=source.model_id,
        sha256=file_sha256(directory / INT8_MODEL),
        passed=passes(reference, quantized),
        revision=source.revision,
        threshold=THRESHOLD,
        malicious_cases=sum(labels),
        benign_cases=len(labels) - sum(labels),
        fp32_auc=round(reference.auc, 6),
        int8_auc=round(quantized.auc, 6),
        fp32_recall=round(reference.recall, 6),
        int8_recall=round(quantized.recall, 6),
        max_score_delta=round(
            max(abs(left - right) for left, right in zip(reference_scores, quantized_scores, strict=True)), 6
        ),
    )


def install(source: ModelSource, root: Path, output: Path) -> None:
    target = output / source.model_id
    target.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(root / source.directory / INT8_MODEL, target / MODEL_FILE)
    shutil.copyfile(root / source.directory / TOKENIZER_FILE, target / TOKENIZER_FILE)


def build_report(
    root: Path, output: Path, cases: Sequence[LabelledText], scorer: Scorer, sources: Sequence[ModelSource] = MODELS
) -> list[ParityEntry]:
    entries = [evaluate(source, root, cases, scorer) for source in sources]
    output.mkdir(parents=True, exist_ok=True)
    for source, entry in zip(sources, entries, strict=True):
        if entry.passed:
            install(source, root, output)
    report = {"models": [asdict(entry) for entry in entries]}
    (output / PARITY_FILE).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return entries


def parse_arguments(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Gate the int8 Prompt Guard 2 exports against their fp32 exports.")
    parser.add_argument("--source", type=Path, required=True, help="directory holding pg2-86m/ and pg2-22m/")
    parser.add_argument("--datasets", type=Path, required=True, help="evals/datasets directory with the parity set")
    parser.add_argument("--output", type=Path, required=True, help="model directory shipped in the image")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    arguments = parse_arguments(sys.argv[1:] if argv is None else argv)
    cases = labelled_cases(cast("Path", arguments.datasets))
    entries = build_report(cast("Path", arguments.source), cast("Path", arguments.output), cases, onnx_scores)
    for entry in entries:
        sys.stdout.write(json.dumps(asdict(entry), sort_keys=True) + "\n")
    if not any(entry.passed for entry in entries):
        sys.stderr.write("no Prompt Guard export passed the int8 parity gate\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
