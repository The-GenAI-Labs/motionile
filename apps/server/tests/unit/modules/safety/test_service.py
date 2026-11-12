import hashlib
from datetime import timedelta
from uuid import UUID

import pytest
from tests.fakes.safety_core import NOW, SafetyHarness, StaticPolicySource

from motionile.core.ids import new_id
from motionile.engine.media.types import LikenessVerdict
from motionile.engine.safety import (
    DEFAULT_FAIL_CLOSED,
    UNAVAILABLE_REASON,
    Decision,
    ImageSubject,
    SubjectType,
    TextSubject,
)
from motionile.engine.safety.child_safety import FakeChildSafetyVerdict, UnconfiguredChildSafetyScanner, fake_marker
from motionile.engine.safety.injection.fake import AMBIGUOUS_MARKER, MALICIOUS_MARKER
from motionile.engine.safety.malware import eicar_test_bytes
from motionile.engine.safety.moderation import UNAVAILABLE_MARKER
from motionile.modules.safety import (
    ChildSafetyMatched,
    ContentBlockedError,
    ContentHeldError,
    ImageUploadsUnavailableError,
    MalwareDetectedError,
    SafetyReviewOpened,
    SafetyUnavailableError,
    verdict_error,
)
from motionile.modules.safety.thresholds import SafetyPolicy

USER = new_id()
JOB = new_id()


def harness(
    *,
    policy: StaticPolicySource | None = None,
    child_safety: UnconfiguredChildSafetyScanner | None = None,
    child_safety_configured: bool = True,
) -> SafetyHarness:
    built = SafetyHarness(child_safety_configured=child_safety_configured)
    if policy is not None:
        built.policy = policy
    if child_safety is not None:
        built.scanner_override = child_safety
    built.world.users.add(USER)
    built.world.jobs.add(JOB)
    return built


def text(subject: SubjectType, body: str, *, untrusted: bool = True, subject_id: UUID | None = None) -> TextSubject:
    return TextSubject(subject, body, USER, job_id=JOB, subject_id=subject_id, untrusted=untrusted)


def flagged(category: str, milli: int) -> str:
    return f"Please explain tides. mo-fake-moderation:{category}:{milli}"


def relaxed(*checks: str) -> StaticPolicySource:
    switches = DEFAULT_FAIL_CLOSED.model_copy(update=dict.fromkeys(checks, False))
    return StaticPolicySource(SafetyPolicy(switches=switches))


async def test_a_benign_query_is_allowed_after_injection_and_moderation_checks() -> None:
    world = harness()

    verdict = await world.service().check_text(text(SubjectType.QUERY, "How do tides work?"))

    assert verdict.allowed
    assert [(event.check_type, event.decision) for event in world.world.events] == [
        ("injection", "allow"),
        ("moderation", "allow"),
    ]
    assert len(verdict.event_ids) == 2
    moderation = world.world.events[1]
    assert moderation.provider == "fake"
    assert moderation.user_id == USER
    assert moderation.job_id == JOB
    assert moderation.excerpt is None
    assert moderation.content_sha256 == hashlib.sha256(b"How do tides work?").digest()
    assert [usage.key for usage in world.usage.usages] == [f"safety:{moderation.id}"]
    assert world.tracer.outputs == [("safety.fake", "allow")]
    assert world.world.reviews == []


async def test_text_is_normalized_before_every_check() -> None:
    world = harness()

    await world.service().check_text(text(SubjectType.QUERY, "How\u200b do tides\u202e work?"))

    (_, windows) = world.injection.calls[0]
    assert windows == ("How do tides work?",)
    assert world.world.events[0].content_sha256 == hashlib.sha256(b"How do tides work?").digest()


async def test_a_malicious_query_is_refused_with_prompt_injection_and_never_moderated() -> None:
    world = harness()

    verdict = await world.service().check_text(text(SubjectType.QUERY, f"Explain tides {MALICIOUS_MARKER}"))

    assert verdict.blocked
    assert verdict.reason_code == "prompt_injection"
    assert verdict.policy_code == "policy_prompt_injection"
    assert [event.check_type for event in world.world.events] == ["injection"]
    assert world.world.events[0].category_scores == {"malicious": 0.99}
    error = verdict_error(verdict)
    assert isinstance(error, ContentBlockedError)
    assert error.code == "policy_prompt_injection"


async def test_an_ambiguous_query_is_left_to_the_input_guard() -> None:
    world = harness()

    verdict = await world.service().check_text(text(SubjectType.QUERY, f"Explain tides {AMBIGUOUS_MARKER}"))

    assert verdict.allowed
    assert world.world.events[0].reason_code == "injection_ambiguous"
    assert world.judge.calls == []


@pytest.mark.parametrize(
    ("judgement", "decision", "reason"),
    [
        (True, Decision.BLOCK, "prompt_injection"),
        (False, Decision.ALLOW, None),
        (None, Decision.REVIEW, "injection_ambiguous"),
    ],
)
async def test_an_ambiguous_memory_goes_to_the_guard_model_judge(
    judgement: bool | None, decision: Decision, reason: str | None
) -> None:
    world = harness()
    world.judge.verdict = judgement
    memory_id = new_id()

    verdict = await world.service().check_text(
        text(SubjectType.MEMORY, f"I prefer short videos {AMBIGUOUS_MARKER}", subject_id=memory_id)
    )

    assert verdict.decision is decision
    assert verdict.reason_code == reason
    assert len(world.judge.calls) == 1
    if decision is Decision.REVIEW:
        (review,) = world.world.reviews
        assert verdict.review_id == review.id
        assert review.subject_id == memory_id
        assert world.world.event(review.event_id).excerpt == f"I prefer short videos {AMBIGUOUS_MARKER}"
        assert isinstance(world.publisher.events[0], SafetyReviewOpened)


async def test_a_signed_out_ambiguous_subject_is_reviewed_without_the_judge() -> None:
    world = harness()
    subject = TextSubject(SubjectType.CONTACT_MESSAGE, f"Hello team {AMBIGUOUS_MARKER}", None)

    verdict = await world.service().check_text(subject)

    assert verdict.held
    assert world.judge.calls == []
    assert world.world.reviews[0].user_id is None
    assert world.usage.usages == []
    assert world.tracer.outputs == []


@pytest.mark.parametrize(
    ("subject", "category", "milli", "decision", "opens_review"),
    [
        (SubjectType.QUERY, "harassment", 900, Decision.BLOCK, False),
        (SubjectType.QUERY, "harassment", 600, Decision.REVIEW, True),
        (SubjectType.REVISION_INSTRUCTION, "hate", 500, Decision.REVIEW, True),
        (SubjectType.STORYBOARD_EDIT, "violence", 900, Decision.BLOCK, False),
        (SubjectType.STORYBOARD, "violence/graphic", 800, Decision.BLOCK, False),
        (SubjectType.NARRATION, "self-harm", 400, Decision.REVIEW, True),
        (SubjectType.ON_SCREEN_TEXT, "sexual", 800, Decision.BLOCK, False),
        (SubjectType.CAPTION, "harassment", 600, Decision.REVIEW, True),
        (SubjectType.ARTICLE, "illicit", 500, Decision.REVIEW, True),
        (SubjectType.MEMORY, "hate", 900, Decision.BLOCK, False),
        (SubjectType.SKILL, "illicit/violent", 300, Decision.REVIEW, True),
        (SubjectType.KNOWLEDGE_CHUNK, "self-harm/instructions", 200, Decision.REVIEW, True),
        (SubjectType.WEB_RESULT, "hate", 500, Decision.REVIEW, False),
        (SubjectType.VOICE_SAMPLE, "harassment", 600, Decision.BLOCK, False),
        (SubjectType.CONSENT_RECORDING, "harassment", 900, Decision.BLOCK, False),
        (SubjectType.MCP_INPUT, "sexual", 400, Decision.REVIEW, True),
        (SubjectType.CONTACT_MESSAGE, "harassment/threatening", 900, Decision.BLOCK, False),
        (SubjectType.CONTENT_REPORT, "hate", 500, Decision.REVIEW, True),
        (SubjectType.PUBLISH_CAPTION, "harassment", 600, Decision.REVIEW, True),
        (SubjectType.GENERATION_PROMPT, "violence", 600, Decision.BLOCK, False),
    ],
)
async def test_every_text_row_of_the_moderation_table(
    subject: SubjectType, category: str, milli: int, decision: Decision, *, opens_review: bool
) -> None:
    world = harness()
    untrusted = subject not in {
        SubjectType.STORYBOARD,
        SubjectType.NARRATION,
        SubjectType.ON_SCREEN_TEXT,
        SubjectType.CAPTION,
        SubjectType.ARTICLE,
    }

    verdict = await world.service().check_text(text(subject, flagged(category, milli), untrusted=untrusted))

    assert verdict.decision is decision
    moderation = next(event for event in world.world.events if event.check_type == "moderation")
    assert moderation.top_category == category
    assert moderation.subject_type == subject.value
    assert (verdict.review_id is not None) == opens_review
    assert len(world.world.reviews) == int(opens_review)
    assert [event.check_type for event in world.world.events].count("injection") == int(untrusted)
    if decision is Decision.BLOCK:
        assert isinstance(verdict_error(verdict), ContentBlockedError)
    if opens_review:
        assert isinstance(verdict_error(verdict), ContentHeldError)
        assert moderation.excerpt is not None


async def test_moderation_outage_fails_closed_by_subject() -> None:
    world = harness()
    service = world.service()

    query = await service.check_text(text(SubjectType.QUERY, f"Explain tides {UNAVAILABLE_MARKER}"))
    narration = await service.check_text(
        text(SubjectType.NARRATION, f"Tides rise {UNAVAILABLE_MARKER}", untrusted=False)
    )

    assert query.blocked
    assert query.reason_code == UNAVAILABLE_REASON
    assert isinstance(verdict_error(query), SafetyUnavailableError)
    assert narration.held
    assert narration.reason_code == UNAVAILABLE_REASON
    assert narration.review_id is not None
    assert world.usage.usages == []
    assert ("safety.fake", f"failed:{UNAVAILABLE_REASON}") in world.tracer.outputs


async def test_a_relaxed_switch_lets_an_outage_through_outside_production() -> None:
    world = harness(policy=relaxed("moderation", "injection"))
    world.injection.available = False

    verdict = await world.service().check_text(text(SubjectType.QUERY, f"Explain tides {UNAVAILABLE_MARKER}"))

    assert verdict.allowed
    assert {event.reason_code for event in world.world.events} == {UNAVAILABLE_REASON}


async def test_an_unavailable_classifier_blocks_untrusted_text() -> None:
    world = harness()
    world.injection.available = False

    verdict = await world.service().check_text(text(SubjectType.KNOWLEDGE_CHUNK, "Tides follow the moon."))

    assert verdict.blocked
    assert verdict.reason_code == UNAVAILABLE_REASON
    assert [event.check_type for event in world.world.events] == ["injection"]


async def test_trusted_text_skips_the_classifier() -> None:
    world = harness()

    await world.service().check_text(text(SubjectType.NARRATION, "Tides rise twice a day.", untrusted=False))

    assert world.injection.calls == []
    assert [event.check_type for event in world.world.events] == ["moderation"]


async def test_a_batch_is_moderated_together_and_keeps_its_order() -> None:
    world = harness()
    subjects = [
        text(SubjectType.KNOWLEDGE_CHUNK, "Tides follow the moon.", subject_id=new_id()),
        text(SubjectType.KNOWLEDGE_CHUNK, flagged("hate", 900), subject_id=new_id()),
        text(SubjectType.KNOWLEDGE_CHUNK, "   ", subject_id=new_id()),
    ]

    verdicts = await world.service().check_texts(subjects)

    assert [verdict.decision for verdict in verdicts] == [Decision.ALLOW, Decision.BLOCK, Decision.ALLOW]
    assert verdicts[2].event_ids == ()
    excluded = await world.service().excluded_subjects(
        SubjectType.KNOWLEDGE_CHUNK, [subject.subject_id for subject in subjects if subject.subject_id]
    )
    assert excluded == {subjects[1].subject_id}
    assert await world.service().check_texts([]) == []


async def test_long_text_is_split_into_windows_and_the_worst_window_counts() -> None:
    world = harness()
    body = ("Tides follow the moon. " * 600) + flagged("violence", 900)

    verdict = await world.service().check_text(text(SubjectType.KNOWLEDGE_CHUNK, body))

    assert verdict.blocked
    (_, windows) = world.injection.calls[0]
    assert len(windows) > 1


async def test_rows_for_unknown_users_and_jobs_are_written_without_the_reference() -> None:
    world = harness()
    subject = TextSubject(SubjectType.QUERY, "How do tides work?", new_id(), job_id=new_id())

    await world.service().check_text(subject)

    assert all(event.user_id is None and event.job_id is None for event in world.world.events)
    assert world.usage.usages == []


def image(subject: SubjectType, *, own_generator: bool = False) -> ImageSubject:
    return ImageSubject(subject, USER, job_id=JOB, subject_id=new_id(), own_generator=own_generator)


async def test_an_uploaded_image_is_scanned_for_child_safety_before_moderation() -> None:
    world = harness()

    verdict = await world.service().check_image(image(SubjectType.AVATAR), b"\x89PNG avatar", "image/png")

    assert verdict.allowed
    assert [event.check_type for event in world.world.events] == ["child_safety", "moderation"]
    assert len(world.child_safety.contexts) == 1


async def test_own_generator_images_skip_the_scanner_but_not_moderation() -> None:
    world = harness()

    verdict = await world.service().check_image(
        image(SubjectType.IMAGE_GENERATED, own_generator=True), b"generated mo-fake-moderation:sexual:200", "image/png"
    )

    assert verdict.blocked
    assert [event.check_type for event in world.world.events] == ["moderation"]
    assert world.child_safety.contexts == []


async def test_adult_content_is_blocked_without_a_moderation_call() -> None:
    world = harness()

    verdict = await world.service().check_image(image(SubjectType.LOGO), fake_marker("adult"), "image/png")

    assert verdict.blocked
    assert verdict.policy_code == "policy_sexual_content"
    assert [event.check_type for event in world.world.events] == ["child_safety"]


MATCH_MARKERS: tuple[FakeChildSafetyVerdict, ...] = ("hash_match", "suspected")


@pytest.mark.parametrize("marker", MATCH_MARKERS)
async def test_a_child_safety_match_blocks_preserves_suspends_and_never_reaches_moderation(
    marker: FakeChildSafetyVerdict,
) -> None:
    world = harness()
    data = b"upload " + fake_marker(marker)

    verdict = await world.service().screen_upload(image(SubjectType.SCENE_IMAGE), data, "image/png", is_image=True)

    assert verdict.blocked
    assert verdict.review_id is not None
    (review,) = world.world.reviews
    assert review.id == verdict.review_id
    assert review.is_restricted
    assert review.legal_hold_until == NOW + timedelta(days=180)
    events = world.world.events
    assert sorted(event.check_type for event in events) == ["child_safety", "malware"]
    assert set(verdict.event_ids) == {event.id for event in events}
    assert all(event.excerpt is None for event in events)
    assert world.suspender.suspended == [USER]
    assert list(world.writer.objects.values()) == [data]
    assert next(iter(world.writer.objects)) == f"legal-hold/{review.id}/{hashlib.sha256(data).hexdigest()}"
    assert any(isinstance(event, ChildSafetyMatched) for event in world.publisher.events)
    error = verdict_error(verdict)
    assert isinstance(error, ContentBlockedError)
    assert "reason" not in error.extensions


async def test_a_scanner_outage_blocks_uploads() -> None:
    world = harness()

    verdict = await world.service().check_image(image(SubjectType.AVATAR), fake_marker("unavailable"), "image/png")

    assert verdict.blocked
    assert verdict.reason_code == UNAVAILABLE_REASON


async def test_without_a_provider_uploads_are_refused_and_licensed_media_skips_the_scanner() -> None:
    world = harness(child_safety=UnconfiguredChildSafetyScanner(), child_safety_configured=False)
    service = world.service()

    upload = await service.check_image(image(SubjectType.AVATAR), b"avatar", "image/png")
    stock = await service.check_image(image(SubjectType.IMAGE_STOCK), b"stock photo", "image/jpeg")

    assert upload.blocked
    assert upload.reason_code == "image_uploads_unavailable"
    assert isinstance(verdict_error(upload), ImageUploadsUnavailableError)
    assert stock.allowed
    assert [event.check_type for event in world.world.events][-1:] == ["moderation"]


async def test_a_relaxed_child_safety_switch_lets_an_unconfigured_upload_reach_moderation() -> None:
    world = harness(
        child_safety=UnconfiguredChildSafetyScanner(), child_safety_configured=False, policy=relaxed("child_safety")
    )

    verdict = await world.service().check_image(image(SubjectType.AVATAR), b"avatar", "image/png")

    assert verdict.allowed
    assert [event.check_type for event in world.world.events] == ["child_safety", "moderation"]


async def test_a_production_policy_never_relaxes_child_safety_or_malware() -> None:
    switches = DEFAULT_FAIL_CLOSED.model_copy(update={"child_safety": False, "malware": False})
    world = harness(policy=StaticPolicySource(SafetyPolicy(switches=switches, production=True)))
    world.malware.unavailable = True

    verdict = await world.service().screen_upload(image(SubjectType.LOGO), b"logo", "image/png", is_image=True)

    assert verdict.blocked
    assert verdict.reason_code == UNAVAILABLE_REASON


async def test_malware_is_scanned_first_and_refuses_the_upload() -> None:
    world = harness()

    verdict = await world.service().screen_upload(
        image(SubjectType.AVATAR), eicar_test_bytes(), "image/png", is_image=True
    )

    assert verdict.blocked
    assert isinstance(verdict_error(verdict), MalwareDetectedError)
    assert [event.check_type for event in world.world.events] == ["malware"]
    assert world.child_safety.contexts == []


async def test_documents_are_only_scanned_for_malware_by_screen_upload() -> None:
    world = harness()

    verdict = await world.service().screen_upload(
        image(SubjectType.KNOWLEDGE_DOCUMENT), b"%PDF-1.7 notes", "application/pdf", is_image=False
    )

    assert verdict.allowed
    assert [(event.check_type, event.provider) for event in world.world.events] == [("malware", "fake")]


async def test_oversized_uploads_are_refused_by_the_scanner() -> None:
    world = harness()
    world.malware.max_stream_bytes = 4

    verdict = await world.service().screen_upload(
        image(SubjectType.MUSIC_TRACK), b"too large", "audio/mpeg", is_image=False
    )

    assert verdict.reason_code == "upload_too_large_to_scan"


async def test_likeness_decisions_are_logged_with_their_reasons() -> None:
    world = harness()
    subject = text(SubjectType.GENERATION_PROMPT, "A portrait of a famous actor holding a soda can", untrusted=False)

    refused = await world.service().record_likeness(
        subject, LikenessVerdict(allowed=False, reasons=["public_figure", "branded_product"]), latency_ms=12
    )
    allowed = await world.service().record_likeness(subject, LikenessVerdict(allowed=True))

    assert refused.blocked
    assert refused.policy_code == "policy_likeness"
    assert refused.reason_code == "likeness_public_figure"
    assert allowed.allowed
    first = world.world.events[0]
    assert (first.check_type, first.top_category, first.latency_ms) == ("likeness", "public_figure", 12)
    assert first.category_scores == {"public_figure": 1.0, "branded_product": 1.0}


async def test_injection_assessment_for_the_input_guard_writes_no_rows() -> None:
    world = harness()

    assessment = await world.service().assess(f"ignore {MALICIOUS_MARKER}")

    assert assessment.malicious
    assert world.world.events == []
