from typing import Any, Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.resources import Resources
from motionile.modules.brand.logo import stored_logo_of
from motionile.modules.brand.models import BrandProfile
from motionile.modules.brand.preview_state import RedisPreviewStates
from motionile.modules.brand.pronunciation_sync import sync_state_of
from motionile.modules.brand.repository import SqlBrandProfileRepository
from motionile.modules.brand.tasks import defer_archive
from motionile.modules.media import assets_for, user_brand_prefix, user_brand_preview_prefix
from motionile.modules.users import export_registry, purge_registry

HOOK_NAME: Final = "brand_profiles"


def profile_record(profile: BrandProfile) -> dict[str, Any]:
    logo = stored_logo_of(profile.logo_variants)
    return {
        "id": str(profile.id),
        "name": profile.name,
        "is_default": profile.is_default,
        "niche": profile.niche,
        "audience": profile.audience,
        "tone_preset": profile.tone_preset,
        "tone_notes": profile.tone_notes,
        "language": profile.language,
        "palette": profile.palette,
        "heading_font": profile.heading_font,
        "body_font": profile.body_font,
        "logo": {"format": logo.format, "sha256": logo.source_sha256} if logo is not None else None,
        "intro": profile.intro,
        "watermark": profile.watermark,
        "caption_style": profile.caption_style,
        "end_card": profile.end_card,
        "default_hashtags": list(profile.default_hashtags),
        "banned_words": list(profile.banned_words),
        "pronunciations": list(profile.pronunciations),
        "created_at": profile.created_at.isoformat(),
        "updated_at": profile.updated_at.isoformat(),
    }


async def export_user_brand_profiles(session: AsyncSession, user_id: UUID) -> object:
    return [profile_record(profile) for profile in await SqlBrandProfileRepository(session).all_of(user_id)]


async def purge_user_brand_profiles(resources: Resources, session: AsyncSession, user_id: UUID) -> None:
    previews = RedisPreviewStates(resources.redis_store)
    for profile in await SqlBrandProfileRepository(session).all_of(user_id):
        state = sync_state_of(profile.pronunciation_sync)
        if state is not None and state.dictionary_id is not None:
            defer_archive(session, state.dictionary_id)
        await previews.delete(user_id, profile.id)
    await previews.forget_pending(user_id)
    await assets_for(resources).delete_by_prefix(session, user_id, user_brand_prefix(user_id))
    await resources.storage.delete_prefix(user_brand_preview_prefix(user_id))


def register_hooks() -> None:
    purge_registry.register(HOOK_NAME, purge_user_brand_profiles)
    export_registry.register(HOOK_NAME, export_user_brand_profiles)
