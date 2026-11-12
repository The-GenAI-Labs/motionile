import hashlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Final, Literal

from motionile.engine.safety.types import (
    ChildSafetyResult,
    ClassifierVerdict,
    HashMatch,
    HashMatchVerdict,
    ScanContext,
)

type FakeChildSafetyVerdict = Literal["benign", "hash_match", "suspected", "adult", "unscorable", "unavailable"]

FAKE_PROVIDER: Final = "fake"
FAKE_MARKER_PREFIX: Final = b"MOTIONILE-FAKE-CHILD-SAFETY:"
FAKE_MARKER_VERDICTS: Final[tuple[FakeChildSafetyVerdict, ...]] = (
    "hash_match",
    "suspected",
    "adult",
    "unscorable",
    "unavailable",
)
FAKE_HASH_TYPE: Final = "fake_sha256"
FAKE_HASH_SET: Final = "fake"
SUSPECTED_SCORE: Final = 0.98
ADULT_SCORE: Final = 0.97
BENIGN_SCORE: Final = 0.001
MAX_RECORDED_SCANS: Final = 64


def fake_marker(verdict: FakeChildSafetyVerdict) -> bytes:
    return FAKE_MARKER_PREFIX + verdict.encode("ascii")


def system_now() -> datetime:
    return datetime.now(UTC)


def marked_verdict(data: bytes) -> FakeChildSafetyVerdict | None:
    if FAKE_MARKER_PREFIX not in data:
        return None
    for verdict in FAKE_MARKER_VERDICTS:
        if fake_marker(verdict) in data:
            return verdict
    return None


def fake_result(verdict: FakeChildSafetyVerdict, media_sha256: str, checked_at: datetime) -> ChildSafetyResult:
    if verdict == "unavailable":
        return ChildSafetyResult.unavailable(FAKE_PROVIDER, media_sha256, checked_at)
    if verdict == "hash_match":
        match = HashMatch(
            hash_type=FAKE_HASH_TYPE,
            hash_set=FAKE_HASH_SET,
            match_kind="csam",
            distance=0.0,
            source_reference=f"fake-{media_sha256[:16]}",
        )
        return ChildSafetyResult(
            provider=FAKE_PROVIDER,
            provider_request_id=f"fake-{media_sha256[:24]}",
            media_sha256=media_sha256,
            hash_verdict=HashMatchVerdict.MATCH,
            matches=(match,),
            classifier_verdict=ClassifierVerdict.UNSCORABLE,
            csam_score=None,
            adult_score=None,
            checked_at=checked_at,
        )
    classifier, csam, adult = {
        "benign": (ClassifierVerdict.BENIGN, BENIGN_SCORE, BENIGN_SCORE),
        "suspected": (ClassifierVerdict.SUSPECTED_CSAM, SUSPECTED_SCORE, BENIGN_SCORE),
        "adult": (ClassifierVerdict.ADULT, BENIGN_SCORE, ADULT_SCORE),
        "unscorable": (ClassifierVerdict.UNSCORABLE, None, None),
    }[verdict]
    return ChildSafetyResult(
        provider=FAKE_PROVIDER,
        provider_request_id=f"fake-{media_sha256[:24]}",
        media_sha256=media_sha256,
        hash_verdict=HashMatchVerdict.NO_MATCH,
        matches=(),
        classifier_verdict=classifier,
        csam_score=csam,
        adult_score=adult,
        checked_at=checked_at,
    )


@dataclass
class FakeChildSafetyScanner:
    verdicts: Mapping[str, FakeChildSafetyVerdict] = field(default_factory=dict[str, FakeChildSafetyVerdict])
    now: Callable[[], datetime] = system_now
    contexts: list[ScanContext] = field(default_factory=list[ScanContext])

    @property
    def name(self) -> str:
        return FAKE_PROVIDER

    async def scan_image(self, data: bytes, media_type: str, context: ScanContext) -> ChildSafetyResult:  # noqa: ARG002
        self.contexts.append(context)
        del self.contexts[:-MAX_RECORDED_SCANS]
        media_sha256 = hashlib.sha256(data).hexdigest()
        verdict = self.verdicts.get(media_sha256) or marked_verdict(data) or "benign"
        return fake_result(verdict, media_sha256, self.now())
