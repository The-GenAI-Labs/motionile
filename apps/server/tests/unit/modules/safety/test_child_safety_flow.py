import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from tests.fakes.storage import InMemoryStorage

from motionile.core.clock import FrozenClock
from motionile.engine.safety import (
    CheckType,
    ChildSafetyResult,
    ClassifierVerdict,
    Decision,
    HashMatch,
    HashMatchVerdict,
    ImageSubject,
    ScanContext,
    SubjectType,
)
from motionile.engine.safety.child_safety import FakeChildSafetyScanner, FakeChildSafetyVerdict, fake_marker
from motionile.modules.media.keys import legal_hold_key
from motionile.modules.safety.child_safety_flow import (
    LEGAL_HOLD_MINIMUM,
    ChildSafetyGate,
    ChildSafetyMatch,
    ChildSafetyPolicy,
    assess_child_safety,
)
from motionile.modules.safety.quarantine import LegalHoldVault, StorageEvidenceWriter

NOW = datetime(2026, 11, 6, 9, 0, tzinfo=UTC)
USER_ID = UUID("0199eb00-0000-7000-8000-0000000b0001")
REVIEW_ID = UUID("0199eb00-0000-7000-8000-0000000c0001")
EVENT_ID = UUID("0199eb00-0000-7000-8000-0000000d0001")
IMAGE = b"\x89PNG\r\n\x1a\nuploaded avatar"
SHA256 = hashlib.sha256(IMAGE).hexdigest()
SUBJECT = ImageSubject(SubjectType.AVATAR, USER_ID)


def result_for(
    *,
    hash_verdict: HashMatchVerdict = HashMatchVerdict.NO_MATCH,
    classifier: ClassifierVerdict = ClassifierVerdict.BENIGN,
    csam: float | None = 0.001,
    adult: float | None = 0.002,
) -> ChildSafetyResult:
    matches = (
        (HashMatch("saferhashv0", "ncmec", "csam", 12.0, "source-1"),) if hash_verdict is HashMatchVerdict.MATCH else ()
    )
    return ChildSafetyResult(
        provider="hive",
        provider_request_id="task-1",
        media_sha256=SHA256,
        hash_verdict=hash_verdict,
        matches=matches,
        classifier_verdict=classifier,
        csam_score=csam,
        adult_score=adult,
        checked_at=NOW,
    )


@dataclass
class RecordedMatches:
    matches: list[ChildSafetyMatch] = field(default_factory=list[ChildSafetyMatch])

    async def record_child_safety_match(self, match: ChildSafetyMatch) -> UUID:
        self.matches.append(match)
        return EVENT_ID


@dataclass
class RecordedAlerts:
    alerts: list[tuple[UUID | None, UUID]] = field(default_factory=list[tuple[UUID | None, UUID]])

    def child_safety_matched(self, *, user_id: UUID | None, review_id: UUID) -> None:
        self.alerts.append((user_id, review_id))


@dataclass
class FailingWriter:
    async def write(self, key: str, data: bytes, *, sha256: bytes, metadata: Mapping[str, str]) -> None:
        raise ConnectionError(f"{key} {len(data)} {len(sha256)} {len(metadata)}")


@dataclass
class RaisingScanner:
    @property
    def name(self) -> str:
        return "hive"

    async def scan_image(self, data: bytes, media_type: str, context: ScanContext) -> ChildSafetyResult:
        raise RuntimeError(f"{media_type} {len(data)} {context.subject_type}")


async def no_pause(_seconds: float) -> None:
    return None


@dataclass
class Harness:
    storage: InMemoryStorage = field(default_factory=InMemoryStorage)
    records: RecordedMatches = field(default_factory=RecordedMatches)
    alerts: RecordedAlerts = field(default_factory=RecordedAlerts)
    scanner: FakeChildSafetyScanner = field(default_factory=FakeChildSafetyScanner)

    def gate(self, *, policy: ChildSafetyPolicy | None = None, vault: LegalHoldVault | None = None) -> ChildSafetyGate:
        return ChildSafetyGate(
            self.scanner,
            vault or LegalHoldVault(StorageEvidenceWriter(self.storage), legal_hold_key),
            self.records,
            self.alerts,
            clock=FrozenClock(NOW),
            policy=policy,
            ids=lambda: REVIEW_ID,
        )


def marked(verdict: FakeChildSafetyVerdict) -> bytes:
    return IMAGE + fake_marker(verdict)


type Expected = tuple[Decision, str | None, str | None, bool]

HASH_MATCHED = result_for(
    hash_verdict=HashMatchVerdict.MATCH, classifier=ClassifierVerdict.UNSCORABLE, csam=None, adult=None
)
UNAVAILABLE = ChildSafetyResult.unavailable("hive", SHA256, NOW)
CLASSIFIER_DOWN = result_for(classifier=ClassifierVerdict.UNAVAILABLE, csam=None, adult=None)


@pytest.mark.parametrize(
    ("result", "fail_closed", "expected"),
    [
        (result_for(), True, (Decision.ALLOW, None, None, False)),
        (HASH_MATCHED, True, (Decision.BLOCK, "child_safety_match", "policy_abuse", True)),
        (
            result_for(classifier=ClassifierVerdict.SUSPECTED_CSAM, csam=0.98),
            True,
            (Decision.BLOCK, "child_safety_suspected", "policy_abuse", True),
        ),
        (
            result_for(classifier=ClassifierVerdict.ADULT, adult=0.96),
            True,
            (Decision.BLOCK, "adult_content", "policy_sexual_content", False),
        ),
        (
            result_for(classifier=ClassifierVerdict.UNSCORABLE, csam=None, adult=None),
            True,
            (Decision.ALLOW, None, None, False),
        ),
        (UNAVAILABLE, True, (Decision.BLOCK, "safety_unavailable", None, False)),
        (UNAVAILABLE, False, (Decision.REVIEW, "safety_unavailable", None, False)),
        (CLASSIFIER_DOWN, True, (Decision.BLOCK, "safety_unavailable", None, False)),
    ],
)
def test_results_map_to_decisions(result: ChildSafetyResult, fail_closed: bool, expected: Expected) -> None:
    assessment = assess_child_safety(result, ChildSafetyPolicy(fail_closed=fail_closed), latency_ms=42)

    assert (assessment.decision, assessment.reason_code, assessment.policy_code, assessment.legal_hold) == expected
    assert assessment.outcome.check is CheckType.CHILD_SAFETY
    assert assessment.outcome.decision is expected[0]
    assert assessment.outcome.reason_code == expected[1]
    assert assessment.outcome.provider == "hive"
    assert assessment.outcome.latency_ms == 42


def test_a_hash_only_provider_is_accepted_when_the_classifier_is_not_required() -> None:
    result = result_for(classifier=ClassifierVerdict.UNAVAILABLE, csam=None, adult=None)

    assessment = assess_child_safety(result, ChildSafetyPolicy(require_classifier=False), latency_ms=1)

    assert assessment.decision is Decision.ALLOW


def test_scores_and_top_category_are_carried_without_content() -> None:
    suspected = assess_child_safety(
        result_for(classifier=ClassifierVerdict.SUSPECTED_CSAM, csam=0.98, adult=0.01),
        ChildSafetyPolicy(),
        latency_ms=0,
    )

    assert dict(suspected.outcome.scores) == {"csam": 0.98, "adult": 0.01}
    assert suspected.outcome.top_category == "csam"
    assert suspected.outcome.model is None


def test_the_legal_hold_is_never_shorter_than_180_days() -> None:
    with pytest.raises(ValueError, match="180 days"):
        ChildSafetyPolicy(legal_hold=timedelta(days=179))
    assert ChildSafetyPolicy(legal_hold=timedelta(days=365)).legal_hold == timedelta(days=365)


async def test_benign_images_pass_without_records_or_evidence() -> None:
    harness = Harness()

    screening = await harness.gate().screen(SUBJECT, IMAGE, "image/png")

    assert screening.decision is Decision.ALLOW
    assert not screening.recorded
    assert screening.verdict().allowed
    assert harness.storage.objects == {}
    assert harness.records.matches == []
    assert harness.alerts.alerts == []
    assert harness.scanner.contexts == [ScanContext(SubjectType.AVATAR, USER_ID)]


async def test_adult_images_are_blocked_without_a_legal_hold() -> None:
    harness = Harness()

    screening = await harness.gate().screen(SUBJECT, marked("adult"), "image/png")

    assert screening.verdict().blocked
    assert screening.verdict().policy_code == "policy_sexual_content"
    assert not screening.recorded
    assert harness.storage.objects == {}
    assert harness.alerts.alerts == []


@pytest.mark.parametrize("verdict", ["hash_match", "suspected"])
async def test_a_match_preserves_evidence_records_a_restricted_review_and_alerts(
    verdict: FakeChildSafetyVerdict,
) -> None:
    harness = Harness()
    data = marked(verdict)
    digest = hashlib.sha256(data)

    screening = await harness.gate().screen(SUBJECT, data, "image/png")

    key = f"legal-hold/{REVIEW_ID}/{digest.hexdigest()}"
    assert list(harness.storage.objects) == [key]
    assert harness.storage.objects[key].data == data
    match = harness.records.matches[0]
    assert match.review_id == REVIEW_ID
    assert match.user_id == USER_ID
    assert match.subject == SUBJECT
    assert match.content_sha256 == digest.digest()
    assert match.legal_hold_until == NOW + LEGAL_HOLD_MINIMUM
    assert match.evidence_key == key
    assert match.evidence_preserved
    assert match.outcome.decision is Decision.BLOCK
    assert harness.alerts.alerts == [(USER_ID, REVIEW_ID)]
    verdict_out = screening.verdict()
    assert screening.recorded
    assert verdict_out.blocked
    assert verdict_out.policy_code == "policy_abuse"
    assert verdict_out.review_id == REVIEW_ID
    assert verdict_out.event_ids == (EVENT_ID,)


async def test_a_match_is_still_recorded_and_alerted_when_evidence_cannot_be_written() -> None:
    harness = Harness()
    vault = LegalHoldVault(FailingWriter(), legal_hold_key, attempts=2, pause=no_pause)

    screening = await harness.gate(vault=vault).screen(SUBJECT, marked("hash_match"), "image/png")

    assert screening.verdict().blocked
    assert harness.records.matches[0].evidence_key is None
    assert not harness.records.matches[0].evidence_preserved
    assert harness.alerts.alerts == [(USER_ID, REVIEW_ID)]


async def test_a_longer_hold_policy_extends_the_hold() -> None:
    harness = Harness()
    policy = ChildSafetyPolicy(legal_hold=timedelta(days=400))

    await harness.gate(policy=policy).screen(SUBJECT, marked("suspected"), "image/png")

    assert harness.records.matches[0].legal_hold_until == NOW + timedelta(days=400)


@pytest.mark.parametrize(("fail_closed", "decision"), [(True, Decision.BLOCK), (False, Decision.REVIEW)])
async def test_an_unavailable_provider_fails_closed(fail_closed: bool, decision: Decision) -> None:
    harness = Harness()

    screening = await harness.gate(policy=ChildSafetyPolicy(fail_closed=fail_closed)).screen(
        SUBJECT, marked("unavailable"), "image/png"
    )

    assert screening.decision is decision
    assert screening.verdict().reason_code == "safety_unavailable"
    assert harness.records.matches == []


async def test_a_raising_scanner_is_treated_as_unavailable() -> None:
    harness = Harness()
    gate = ChildSafetyGate(
        RaisingScanner(),
        LegalHoldVault(StorageEvidenceWriter(harness.storage), legal_hold_key),
        harness.records,
        harness.alerts,
        clock=FrozenClock(NOW),
    )

    screening = await gate.screen(SUBJECT, IMAGE, "image/png")

    assert screening.verdict().blocked
    assert screening.result.is_unavailable
    assert screening.result.media_sha256 == SHA256
    assert gate.provider == "hive"


async def test_own_generator_images_are_refused_by_the_gate() -> None:
    with pytest.raises(ValueError, match="own generators"):
        await (
            Harness()
            .gate()
            .screen(ImageSubject(SubjectType.IMAGE_GENERATED, USER_ID, own_generator=True), IMAGE, "image/png")
        )


async def test_extra_event_ids_are_appended_to_the_verdict() -> None:
    harness = Harness()
    other = UUID("0199eb00-0000-7000-8000-0000000e0001")

    screening = await harness.gate().screen(SUBJECT, marked("suspected"), "image/png")

    assert screening.verdict((other,)).event_ids == (EVENT_ID, other)
