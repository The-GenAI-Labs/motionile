from collections.abc import Sequence
from contextlib import suppress
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.engine.ai.job_options import WebSearchMode
from motionile.modules.catalog import TopicBrief, published_topic
from motionile.modules.generation.ports import ChosenVoice, UserPreferences
from motionile.modules.knowledge import RagSource, SourceNotFoundError, SourceNotReadyError, SourceStatus
from motionile.modules.media import VoiceLookup
from motionile.modules.skills import PinValidation, Skill, SkillVersion, validate_pins
from motionile.modules.users import UserPreference
from motionile.modules.voices import Voice, VoiceKind, VoiceNotAvailableError, VoiceStatus

STYLE_LAYER = "style"
SYSTEM_VISIBILITY = "system"
ACTIVE_STATUS = "active"


def web_search_mode(value: str) -> WebSearchMode:
    if value == "on":
        return "on"
    if value == "off":
        return "off"
    return "auto"


class SqlPreferencesLookup:
    async def for_user(self, session: AsyncSession, user_id: UUID) -> UserPreferences:
        statement = select(UserPreference).where(UserPreference.user_id == user_id)
        row = await session.scalar(statement.execution_options(populate_existing=True))
        if row is None:
            return UserPreferences()
        return UserPreferences(
            default_style=row.default_style,
            language=row.language,
            default_voice_id=row.default_voice_id,
            default_aspect=row.default_aspect,
            captions_enabled=row.captions_enabled,
            memory_enabled=row.memory_enabled,
            web_search_default=web_search_mode(row.web_search_default),
        )


class CatalogTopicLookup:
    async def published(self, session: AsyncSession, topic_id: UUID) -> TopicBrief | None:
        return await published_topic(session, topic_id)


class SkillsStyleLookup:
    async def style_exists(self, session: AsyncSession, slug: str) -> bool:
        statement = (
            select(Skill.id)
            .join(SkillVersion, SkillVersion.id == Skill.current_version_id)
            .where(
                Skill.slug == slug,
                Skill.visibility == SYSTEM_VISIBILITY,
                Skill.status == ACTIVE_STATUS,
                Skill.is_enabled.is_(True),
                Skill.deleted_at.is_(None),
                func.jsonb_extract_path_text(SkillVersion.frontmatter, "metadata", "layer") == STYLE_LAYER,
            )
            .limit(1)
        )
        return await session.scalar(statement) is not None


class VoiceCatalogChoices:
    def __init__(self, lookup: VoiceLookup) -> None:
        self._lookup = lookup

    async def choose(self, session: AsyncSession, user_id: UUID, voice_id: UUID) -> ChosenVoice:
        await self._lookup.resolve_selectable(session, user_id, voice_id)
        kind = await session.scalar(select(Voice.kind).where(Voice.id == voice_id))
        return ChosenVoice(voice_id=voice_id, is_cloned=kind == VoiceKind.CLONED.value)

    async def default_for(
        self,
        session: AsyncSession,
        user_id: UUID,
        preferred: UUID | None,
        language: str,
        *,
        built_in_only: bool = False,
    ) -> ChosenVoice:
        if preferred is not None:
            with suppress(VoiceNotAvailableError):
                chosen = await self.choose(session, user_id, preferred)
                if not (built_in_only and chosen.is_cloned):
                    return chosen
        base = language.split("-", maxsplit=1)[0]
        statement = (
            select(Voice.id)
            .where(
                Voice.kind == VoiceKind.BUILTIN.value,
                Voice.status == VoiceStatus.READY.value,
                Voice.provider_voice_id.is_not(None),
                or_(
                    Voice.language == language,
                    Voice.language.startswith(f"{base}-", autoescape=True),
                    Voice.language == base,
                ),
            )
            .order_by((Voice.language == language).desc(), Voice.created_at, Voice.id)
            .limit(1)
        )
        found = await session.scalar(statement)
        if found is None:
            raise VoiceNotAvailableError
        return ChosenVoice(voice_id=found, is_cloned=False)


class SqlSourceChecks:
    async def require_ready(self, session: AsyncSession, user_id: UUID, source_ids: Sequence[UUID]) -> None:
        if not source_ids:
            return
        statement = select(RagSource.id, RagSource.status).where(
            RagSource.id.in_(list(source_ids)), RagSource.user_id == user_id, RagSource.job_id.is_(None)
        )
        found = {row.id: row.status for row in await session.execute(statement)}
        if any(source_id not in found for source_id in source_ids):
            raise SourceNotFoundError
        if any(status != SourceStatus.READY.value for status in found.values()):
            raise SourceNotReadyError


class SqlPinChecks:
    async def validate(
        self, session: AsyncSession, user_id: UUID, pinned_ids: Sequence[UUID], token_budget: int
    ) -> PinValidation:
        return await validate_pins(session, user_id, pinned_ids, token_budget)
