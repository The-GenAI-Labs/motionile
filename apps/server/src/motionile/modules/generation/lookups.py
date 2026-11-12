from collections.abc import Sequence
from contextlib import suppress
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.engine.ai.formats import format_base_of
from motionile.engine.ai.job_options import WebSearchMode
from motionile.modules.brand import BrandProfile
from motionile.modules.catalog import TopicBrief, published_topic
from motionile.modules.generation.ports import ChosenVoice, UserPreferences
from motionile.modules.knowledge import RagSource, SourceNotFoundError, SourceNotReadyError, SourceStatus
from motionile.modules.media import Asset, AssetKind, AssetStatus, VoiceLookup
from motionile.modules.skills import PinValidation, Skill, SkillVersion, validate_pins
from motionile.modules.users import UserPreference
from motionile.modules.voices import Voice, VoiceKind, VoiceNotAvailableError, VoiceStatus

STYLE_LAYER = "style"
FORMAT_LAYER = "format"
USER_UPLOAD_SOURCE = "user_upload"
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


class SqlFormatChecks:
    async def format_served(self, session: AsyncSession, slug: str) -> bool:
        statement = (
            select(Skill.id)
            .where(
                Skill.slug == slug,
                Skill.visibility == SYSTEM_VISIBILITY,
                Skill.layer == FORMAT_LAYER,
                Skill.status == ACTIVE_STATUS,
                Skill.is_enabled.is_(True),
                Skill.deleted_at.is_(None),
                Skill.current_version_id.is_not(None),
            )
            .limit(1)
        )
        return await session.scalar(statement) is not None

    async def user_format_bases(
        self, session: AsyncSession, user_id: UUID, skill_ids: Sequence[UUID]
    ) -> dict[UUID, str | None]:
        if not skill_ids:
            return {}
        statement = (
            select(Skill.id, SkillVersion.frontmatter)
            .join(SkillVersion, SkillVersion.id == Skill.current_version_id)
            .where(
                Skill.id.in_(list(skill_ids)),
                Skill.owner_user_id == user_id,
                Skill.layer == FORMAT_LAYER,
                Skill.deleted_at.is_(None),
            )
        )
        return {row.id: format_base_of(row.frontmatter) for row in await session.execute(statement)}


class SqlBrandChoices:
    async def owned(self, session: AsyncSession, user_id: UUID, profile_id: UUID) -> bool:
        statement = select(BrandProfile.id).where(BrandProfile.id == profile_id, BrandProfile.user_id == user_id)
        return await session.scalar(statement) is not None

    async def default_for(self, session: AsyncSession, user_id: UUID) -> UUID | None:
        statement = select(BrandProfile.id).where(BrandProfile.user_id == user_id, BrandProfile.is_default.is_(True))
        return await session.scalar(statement.limit(1))


class SqlUploadChecks:
    async def owned_uploads(self, session: AsyncSession, user_id: UUID, asset_ids: Sequence[UUID]) -> set[UUID]:
        if not asset_ids:
            return set()
        statement = select(Asset.id).where(
            Asset.id.in_(list(asset_ids)),
            Asset.owner_user_id == user_id,
            Asset.kind == AssetKind.SCENE_IMAGE.value,
            Asset.status == AssetStatus.READY.value,
            Asset.provenance_source == USER_UPLOAD_SOURCE,
        )
        return set(await session.scalars(statement))
