from collections.abc import Sequence
from typing import Final

from motionile.engine.ai.guardrails.rules import injection_verdict

FAKE_INJECTION_MODEL: Final = "fake-prompt-guard"
AMBIGUOUS_MARKER: Final = "mo-fake-injection:ambiguous"
MALICIOUS_MARKER: Final = "mo-fake-injection:malicious"
MALICIOUS_SCORE: Final = 0.99
AMBIGUOUS_SCORE: Final = 0.7
BENIGN_SCORE: Final = 0.01


def fake_score(window: str) -> float:
    if MALICIOUS_MARKER in window or injection_verdict(window) is not None:
        return MALICIOUS_SCORE
    if AMBIGUOUS_MARKER in window:
        return AMBIGUOUS_SCORE
    return BENIGN_SCORE


class FakeInjectionClassifier:
    def __init__(self, model_id: str = FAKE_INJECTION_MODEL) -> None:
        self._model_id = model_id

    @property
    def model_id(self) -> str:
        return self._model_id

    def score(self, windows: Sequence[str]) -> list[float]:
        return [fake_score(window) for window in windows]
