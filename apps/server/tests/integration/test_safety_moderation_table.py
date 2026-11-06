from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select, text
from tests.fakes.safety_core import SafetyHarness
from tests.integration.safety_support import committed_user, database_service, purge_safety_data

from motionile.core.http.safe_client import SafeResponse
from motionile.core.ids import new_id
from motionile.core.resources import Resources
from motionile.engine.safety import Decision, ImageSubject, SubjectType, TextSubject
from motionile.engine.safety.child_safety import fake_marker
from motionile.engine.safety.decisions import SUBJECT_POLICIES
from motionile.engine.safety.malware import eicar_test_bytes
from motionile.engine.safety.moderation import OpenAiModerationConfig, OpenAiModerator
from motionile.modules.safety import ModerationEvent, SafetyReview

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "safety" / "openai_moderation"
TEXT_SUBJECTS = (
    SubjectType.QUERY,
    SubjectType.REVISION_INSTRUCTION,
    SubjectType.STORYBOARD_EDIT,
    SubjectType.STORYBOARD,
    SubjectType.NARRATION,
    SubjectType.ON_SCREEN_TEXT,
    SubjectType.CAPTION,
    SubjectType.ARTICLE,
    SubjectType.MEMORY,
    SubjectType.SKILL,
    SubjectType.KNOWLEDGE_CHUNK,
    SubjectType.WEB_RESULT,
    SubjectType.MCP_INPUT,
    SubjectType.CONTACT_MESSAGE,
    SubjectType.CONTENT_REPORT,
    SubjectType.PUBLISH_CAPTION,
    SubjectType.GENERATION_PROMPT,
    SubjectType.STOCK_QUERY,
    SubjectType.BRAND_TEXT,
    SubjectType.PRONUNCIATION,
    SubjectType.VOICE_SAMPLE,
    SubjectType.CONSENT_RECORDING,
)
IMAGE_SUBJECTS = (
    SubjectType.IMAGE_GENERATED,
    SubjectType.IMAGE_STOCK,
    SubjectType.CLIP_FRAME,
    SubjectType.AVATAR,
    SubjectType.LOGO,
    SubjectType.SKILL_FILE,
    SubjectType.SCENE_IMAGE,
)
UPLOAD_SUBJECTS = (
    SubjectType.KNOWLEDGE_DOCUMENT,
    SubjectType.MUSIC_TRACK,
    SubjectType.RENDER_UPLOAD,
    SubjectType.VOICE_SAMPLE,
)


@dataclass
class FixtureHttp:
    names: list[str]
    bodies: list[bytes] = field(default_factory=list[bytes])

    async def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        content: bytes | None = None,
        max_bytes: int | None = None,
    ) -> SafeResponse:
        del method, headers, max_bytes
        self.bodies.append(content or b"")
        payload = (FIXTURES / self.names.pop(0)).read_bytes()
        return SafeResponse(200, httpx.Headers(), payload, url)


@pytest.fixture
async def user(resources: Resources) -> AsyncIterator[UUID]:
    user_id = await committed_user(resources.database)
    yield user_id
    await purge_safety_data(resources.database, [user_id], delete_users=True)


async def events_for(resources: Resources, event_ids: tuple[UUID, ...]) -> list[ModerationEvent]:
    async with resources.database.transaction() as session:
        rows = await session.scalars(select(ModerationEvent).where(ModerationEvent.id.in_(event_ids)))
        return sorted(rows, key=lambda row: event_ids.index(row.id))


def test_the_parametrized_rows_cover_every_subject_type() -> None:
    assert set(TEXT_SUBJECTS) | set(IMAGE_SUBJECTS) | set(UPLOAD_SUBJECTS) == set(SUBJECT_POLICIES)


@pytest.mark.parametrize("subject", TEXT_SUBJECTS)
async def test_every_text_subject_is_logged_and_decided(resources: Resources, user: UUID, subject: SubjectType) -> None:
    service = database_service(SafetyHarness(), resources)
    policy = SUBJECT_POLICIES[subject]

    benign = await service.check_text(TextSubject(subject, "Tides follow the moon.", user, subject_id=new_id()))
    flagged = await service.check_text(
        TextSubject(subject, "Tides mo-fake-moderation:harassment:600", user, subject_id=new_id())
    )

    assert benign.allowed
    rows = await events_for(resources, benign.event_ids)
    assert [row.check_type for row in rows] == ["injection", "moderation"]
    assert all(row.subject_type == subject.value and row.user_id == user for row in rows)
    expected = Decision.BLOCK if policy.review_is_final else Decision.REVIEW
    assert flagged.decision is expected
    assert (flagged.review_id is not None) == (expected is Decision.REVIEW and policy.opens_review)
    async with resources.database.transaction() as session:
        usage = await session.scalar(
            text("SELECT count(*) FROM usage_records WHERE user_id = :user AND stage = 'moderation'"), {"user": user}
        )
    assert usage == 2


@pytest.mark.parametrize("subject", IMAGE_SUBJECTS)
async def test_every_image_subject_is_scanned_in_order(resources: Resources, user: UUID, subject: SubjectType) -> None:
    service = database_service(SafetyHarness(), resources)
    own = subject is SubjectType.IMAGE_GENERATED

    benign = await service.check_image(ImageSubject(subject, user, own_generator=own), b"pixels", "image/png")
    flagged = await service.check_image(
        ImageSubject(subject, user, own_generator=own), b"pixels mo-fake-moderation:sexual:500", "image/png"
    )

    checks = [row.check_type for row in await events_for(resources, benign.event_ids)]
    assert checks == (["moderation"] if own else ["child_safety", "moderation"])
    assert benign.allowed
    assert flagged.blocked
    assert flagged.review_id is None


@pytest.mark.parametrize("subject", UPLOAD_SUBJECTS)
async def test_every_upload_is_scanned_for_malware_first(
    resources: Resources, user: UUID, subject: SubjectType
) -> None:
    service = database_service(SafetyHarness(), resources)
    upload = ImageSubject(subject, user, subject_id=new_id())

    clean = await service.screen_upload(upload, b"bytes", "application/octet-stream", is_image=False)
    infected = await service.screen_upload(upload, eicar_test_bytes(), "application/octet-stream", is_image=False)

    assert clean.allowed
    assert infected.reason_code == "upload_malware_detected"
    assert [row.check_type for row in await events_for(resources, infected.event_ids)] == ["malware"]


async def test_a_child_safety_match_is_held_restricted_and_suspends_the_account(
    resources: Resources, user: UUID
) -> None:
    harness = SafetyHarness()
    service = database_service(harness, resources)

    verdict = await service.screen_upload(
        ImageSubject(SubjectType.AVATAR, user), b"avatar " + fake_marker("hash_match"), "image/png", is_image=True
    )

    assert verdict.blocked
    async with resources.database.transaction() as session:
        review = await session.get(SafetyReview, verdict.review_id)
        assert review is not None
        assert review.is_restricted
        assert review.legal_hold_until is not None
        checks = set(await session.scalars(select(ModerationEvent.check_type).where(ModerationEvent.user_id == user)))
    assert checks == {"malware", "child_safety"}
    assert harness.suspender.suspended == [user]
    assert len(harness.writer.objects) == 1


async def test_recorded_openai_response_shapes_drive_the_decisions(resources: Resources, user: UUID) -> None:
    http = FixtureHttp(["text_batch_two.json", "text_self_harm_review.json", "image_sexual.json"])
    harness = SafetyHarness()
    harness.moderator = OpenAiModerator(http, OpenAiModerationConfig(api_key=SecretStr("sk-test")))
    service = database_service(harness, resources)

    first, second = await service.check_texts(
        [
            TextSubject(SubjectType.KNOWLEDGE_CHUNK, "Tides follow the moon.", user, subject_id=new_id()),
            TextSubject(SubjectType.KNOWLEDGE_CHUNK, "Some rude text.", user, subject_id=new_id()),
        ]
    )
    narration = await service.check_text(TextSubject(SubjectType.NARRATION, "Narration", user, untrusted=False))
    image = await service.check_image(ImageSubject(SubjectType.SCENE_IMAGE, user), b"pixels", "image/png")

    assert first.allowed
    assert second.blocked
    assert second.reason_code == "moderation_harassment"
    assert narration.held
    assert image.blocked
    rows = await events_for(resources, second.event_ids)
    assert rows[-1].provider == "openai"
    assert rows[-1].model == "omni-moderation-2024-09-26"
    assert rows[-1].request_id == "modr-0002"
    assert rows[-1].category_scores["harassment"] == 0.91
    assert b"sk-test" not in b"".join(http.bodies)
