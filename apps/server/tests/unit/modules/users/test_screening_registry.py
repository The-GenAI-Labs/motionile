from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import cast
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.resources import Resources
from motionile.engine.safety import SubjectType
from motionile.modules.users import (
    ContentScreening,
    PurgeRegistry,
    ScreeningUnavailableError,
    TextToScreen,
    UploadToScreen,
    User,
)
from motionile.modules.users import tasks as users_tasks

USER_ID = UUID("0199eb00-0000-7000-8000-0000000a0001")
NOW = datetime(2026, 11, 6, 3, 20, tzinfo=UTC)
RESOURCES = cast("Resources", object())
SESSION = cast("AsyncSession", object())


@dataclass
class RecordingScreener:
    uploads: list[UploadToScreen] = field(default_factory=list[UploadToScreen])
    texts: list[TextToScreen] = field(default_factory=list[TextToScreen])

    async def screen_upload(self, resources: Resources, upload: UploadToScreen) -> None:
        assert resources is RESOURCES
        self.uploads.append(upload)

    async def screen_text(self, resources: Resources, text: TextToScreen) -> None:
        assert resources is RESOURCES
        self.texts.append(text)


async def test_an_empty_registry_fails_closed() -> None:
    screening = ContentScreening()

    with pytest.raises(ScreeningUnavailableError):
        await screening.screen_upload(RESOURCES, UploadToScreen(SubjectType.AVATAR, USER_ID, b"x", "image/png", True))
    with pytest.raises(ScreeningUnavailableError):
        await screening.screen_text(RESOURCES, TextToScreen(SubjectType.VOICE_SAMPLE, USER_ID, "words"))
    assert not screening.registered


async def test_the_registered_screener_receives_every_request() -> None:
    screening = ContentScreening()
    screener = RecordingScreener()
    screening.register(screener)
    upload = UploadToScreen(SubjectType.AVATAR, USER_ID, b"png", "image/png", is_image=True)
    text = TextToScreen(SubjectType.CONSENT_RECORDING, USER_ID, "the sentence")

    await screening.screen_upload(RESOURCES, upload)
    await screening.screen_text(RESOURCES, text)

    assert screener.uploads == [upload]
    assert screener.texts == [text]
    assert "secret-pixels" not in repr(upload)
    assert "the sentence" not in repr(text)


def test_only_one_screener_may_register() -> None:
    screening = ContentScreening()
    screening.register(RecordingScreener())

    with pytest.raises(ValueError, match="already registered"):
        screening.register(RecordingScreener())


async def test_holds_are_checked_until_one_applies() -> None:
    registry = PurgeRegistry()
    seen: list[str] = []

    async def no_hold(session: AsyncSession, user_id: UUID, now: datetime) -> bool:
        del session, user_id, now
        seen.append("first")
        return False

    async def legal_hold(session: AsyncSession, user_id: UUID, now: datetime) -> bool:
        del session
        seen.append("second")
        return user_id == USER_ID and now == NOW

    registry.register_hold("first", no_hold)
    registry.register_hold("second", legal_hold)

    assert await registry.held(SESSION, USER_ID, NOW)
    assert seen == ["first", "second"]
    assert registry.hold_names() == ("first", "second")
    with pytest.raises(ValueError, match="already exists"):
        registry.register_hold("first", no_hold)


async def test_a_user_under_legal_hold_is_anonymized_not_deleted(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def anonymize(session: AsyncSession, user: User) -> None:
        del session, user
        calls.append("anonymize")

    async def delete_or_anonymize(session: AsyncSession, user: User) -> bool:
        del session, user
        calls.append("delete")
        return True

    monkeypatch.setattr(users_tasks, "anonymize", anonymize)
    monkeypatch.setattr(users_tasks, "delete_or_anonymize", delete_or_anonymize)
    user = User(id=USER_ID)

    assert not await users_tasks.finish_purge(SESSION, user, held=True)
    assert calls == ["anonymize"]
    assert await users_tasks.finish_purge(SESSION, user, held=False)
    assert calls == ["anonymize", "delete"]
