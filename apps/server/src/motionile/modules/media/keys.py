import re
from uuid import UUID

from motionile.core.storage.base import validate_key
from motionile.modules.media.domain import Aspect

MEDIA_ROOT = "media"
WORK_ROOT = "work"
VOICE_ROOT = "voice"
TTS_ROOT = "tts"
MUSIC_ROOT = "music"
VOICE_PREVIEW_ROOT = "voice-preview"
KNOWLEDGE_ROOT = "knowledge"
SKILL_ROOT = "skills"
PRIVATE_ROOT = "private"
BRAND_ROOT = "brand"
LEGAL_HOLD_ROOT = "legal-hold"
RUNTIME_ASSET_ROOT = "runtime-assets"
SCENE_MEDIA_SEGMENT = "scene-media"
BRAND_PREVIEW_SEGMENT = "brand-previews"
STUDIO_SEGMENT = "studio"
STUDIO_EXPORT_SEGMENT = "studio-exports"
BRAND_PREVIEW_EXTENSION = "png"
FRAME_SEQUENCE_NAME = "frames.webps"
EXTENSION_PATTERN = re.compile(r"^[a-z0-9]{1,8}$")
VARIANT_PATTERN = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
SEGMENT_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
CONTENT_HASH_PATTERN = re.compile(r"^[0-9a-f]{64}$")
HASH_PREFIX_LENGTH = 2
SLUGS = {aspect.slug: aspect for aspect in Aspect}


def aspect_slug(aspect: Aspect | str) -> str:
    if isinstance(aspect, Aspect):
        return aspect.slug
    if aspect in SLUGS:
        return aspect
    return Aspect(aspect).slug


def extension(value: str) -> str:
    if EXTENSION_PATTERN.fullmatch(value) is None:
        raise ValueError(f"invalid file extension {value!r}")
    return value


def segment(value: str) -> str:
    if SEGMENT_PATTERN.fullmatch(value) is None or ".." in value:
        raise ValueError(f"invalid key segment {value!r}")
    return value


def user_media_prefix(user_id: UUID) -> str:
    return validate_key(f"{MEDIA_ROOT}/u/{user_id}") + "/"


def render_media_prefix(user_id: UUID, render_id: UUID) -> str:
    return validate_key(f"{MEDIA_ROOT}/u/{user_id}/renders/{render_id}") + "/"


def rendition_key(user_id: UUID, render_id: UUID, aspect: Aspect | str) -> str:
    return validate_key(f"{render_media_prefix(user_id, render_id)}{aspect_slug(aspect)}.mp4")


def poster_key(user_id: UUID, render_id: UUID, aspect: Aspect | str, ext: str) -> str:
    return validate_key(f"{render_media_prefix(user_id, render_id)}poster-{aspect_slug(aspect)}.{extension(ext)}")


def subtitles_key(user_id: UUID, render_id: UUID, ext: str) -> str:
    return validate_key(f"{render_media_prefix(user_id, render_id)}subtitles.{extension(ext)}")


def mixed_audio_key(user_id: UUID, render_id: UUID) -> str:
    return validate_key(f"{render_media_prefix(user_id, render_id)}audio.m4a")


def composition_key(user_id: UUID, render_id: UUID) -> str:
    return validate_key(f"{render_media_prefix(user_id, render_id)}composition.html")


def render_work_prefix(render_id: UUID) -> str:
    return validate_key(f"{WORK_ROOT}/renders/{render_id}") + "/"


def render_work_key(render_id: UUID, *parts: str) -> str:
    if not parts:
        raise ValueError("a work key needs at least one part")
    return validate_key(render_work_prefix(render_id) + "/".join(segment(part) for part in parts))


def job_work_prefix(job_id: UUID) -> str:
    return validate_key(f"{WORK_ROOT}/jobs/{job_id}") + "/"


def composition_check_prefix(job_id: UUID, check_id: str) -> str:
    return validate_key(f"{WORK_ROOT}/jobs/{job_id}/checks/{segment(check_id)}") + "/"


def composition_check_key(job_id: UUID, check_id: str, *parts: str) -> str:
    if not parts:
        raise ValueError("a composition check key needs at least one part")
    return validate_key(composition_check_prefix(job_id, check_id) + "/".join(segment(part) for part in parts))


def user_voice_prefix(user_id: UUID) -> str:
    return validate_key(f"{VOICE_ROOT}/u/{user_id}") + "/"


def voice_prefix(user_id: UUID, voice_id: UUID) -> str:
    return validate_key(f"{VOICE_ROOT}/u/{user_id}/{voice_id}") + "/"


def voice_sample_key(user_id: UUID, voice_id: UUID, index: int, ext: str = "wav") -> str:
    if index < 0:
        raise ValueError("sample index must not be negative")
    return validate_key(f"{voice_prefix(user_id, voice_id)}sample-{index}.{extension(ext)}")


def consent_recording_key(user_id: UUID, voice_id: UUID, ext: str = "wav") -> str:
    return validate_key(f"{voice_prefix(user_id, voice_id)}consent.{extension(ext)}")


def tts_key(content_hash_hex: str, ext: str) -> str:
    if CONTENT_HASH_PATTERN.fullmatch(content_hash_hex) is None:
        raise ValueError("content hash must be 64 lowercase hexadecimal characters")
    return validate_key(f"{TTS_ROOT}/{content_hash_hex[:HASH_PREFIX_LENGTH]}/{content_hash_hex}.{extension(ext)}")


def music_key(track_id: UUID, ext: str) -> str:
    return validate_key(f"{MUSIC_ROOT}/{track_id}.{extension(ext)}")


def user_skill_prefix(user_id: UUID) -> str:
    return validate_key(f"{SKILL_ROOT}/u/{user_id}") + "/"


def skill_version_prefix(user_id: UUID, version_id: UUID) -> str:
    return validate_key(f"{SKILL_ROOT}/u/{user_id}/{version_id}") + "/"


def skill_file_key(user_id: UUID, version_id: UUID, index: int, ext: str) -> str:
    if index < 0:
        raise ValueError("file index must not be negative")
    return validate_key(f"{skill_version_prefix(user_id, version_id)}{index}.{extension(ext)}")


def voice_preview_key(voice_id: UUID, ext: str = "mp3") -> str:
    return validate_key(f"{VOICE_PREVIEW_ROOT}/{voice_id}.{extension(ext)}")


def user_knowledge_prefix(user_id: UUID) -> str:
    return validate_key(f"{KNOWLEDGE_ROOT}/u/{user_id}") + "/"


def knowledge_document_key(user_id: UUID, source_id: UUID, ext: str) -> str:
    return validate_key(f"{user_knowledge_prefix(user_id)}{source_id}/document.{extension(ext)}")


def logo_variant(value: str) -> str:
    if VARIANT_PATTERN.fullmatch(value) is None:
        raise ValueError(f"invalid logo variant {value!r}")
    return value


def scene_media_prefix(user_id: UUID, asset_id: UUID) -> str:
    return validate_key(f"{user_media_prefix(user_id)}{SCENE_MEDIA_SEGMENT}/{asset_id}") + "/"


def scene_media_variant_key(user_id: UUID, asset_id: UUID, aspect: Aspect | str) -> str:
    return validate_key(f"{scene_media_prefix(user_id, asset_id)}{aspect_slug(aspect)}.webp")


def user_private_prefix(user_id: UUID) -> str:
    return validate_key(f"{PRIVATE_ROOT}/u/{user_id}") + "/"


def private_scene_media_prefix(user_id: UUID, asset_id: UUID) -> str:
    return validate_key(f"{user_private_prefix(user_id)}{SCENE_MEDIA_SEGMENT}/{asset_id}") + "/"


def scene_media_original_key(user_id: UUID, asset_id: UUID, ext: str) -> str:
    return validate_key(f"{private_scene_media_prefix(user_id, asset_id)}original.{extension(ext)}")


def scene_media_frames_key(user_id: UUID, asset_id: UUID) -> str:
    return validate_key(f"{private_scene_media_prefix(user_id, asset_id)}{FRAME_SEQUENCE_NAME}")


def user_brand_prefix(user_id: UUID) -> str:
    return validate_key(f"{BRAND_ROOT}/u/{user_id}") + "/"


def brand_profile_prefix(user_id: UUID, profile_id: UUID) -> str:
    return validate_key(f"{user_brand_prefix(user_id)}{profile_id}") + "/"


def brand_logo_key(user_id: UUID, profile_id: UUID, variant: str, ext: str) -> str:
    return validate_key(f"{brand_profile_prefix(user_id, profile_id)}logo-{logo_variant(variant)}.{extension(ext)}")


def user_brand_preview_prefix(user_id: UUID) -> str:
    return validate_key(f"{WORK_ROOT}/{BRAND_PREVIEW_SEGMENT}/u/{user_id}") + "/"


def brand_preview_prefix(user_id: UUID, profile_id: UUID) -> str:
    return validate_key(f"{user_brand_preview_prefix(user_id)}{profile_id}") + "/"


def brand_preview_still_key(
    user_id: UUID, profile_id: UUID, preview_id: UUID, scene_id: str, aspect: Aspect | str
) -> str:
    name = f"{segment(scene_id)}-{aspect_slug(aspect)}.{BRAND_PREVIEW_EXTENSION}"
    return validate_key(f"{brand_preview_prefix(user_id, profile_id)}{preview_id}/{name}")


def legal_hold_prefix(review_id: UUID) -> str:
    return validate_key(f"{LEGAL_HOLD_ROOT}/{review_id}") + "/"


def legal_hold_key(review_id: UUID, content_sha256_hex: str) -> str:
    if CONTENT_HASH_PATTERN.fullmatch(content_sha256_hex) is None:
        raise ValueError("content hash must be 64 lowercase hexadecimal characters")
    return validate_key(f"{legal_hold_prefix(review_id)}{content_sha256_hex}")


def runtime_asset_prefix(asset_id: UUID) -> str:
    return validate_key(f"{RUNTIME_ASSET_ROOT}/{asset_id}") + "/"


def runtime_asset_key(asset_id: UUID, ext: str) -> str:
    return validate_key(f"{runtime_asset_prefix(asset_id)}asset.{extension(ext)}")


def runtime_asset_preview_key(asset_id: UUID, ext: str) -> str:
    return validate_key(f"{runtime_asset_prefix(asset_id)}preview.{extension(ext)}")


def studio_media_prefix(user_id: UUID, project_id: UUID) -> str:
    return validate_key(f"{user_media_prefix(user_id)}{STUDIO_SEGMENT}/{project_id}") + "/"


def studio_private_prefix(user_id: UUID, project_id: UUID) -> str:
    return validate_key(f"{user_private_prefix(user_id)}{STUDIO_SEGMENT}/{project_id}") + "/"


def studio_asset_media_prefix(user_id: UUID, project_id: UUID, asset_id: UUID) -> str:
    return validate_key(f"{studio_media_prefix(user_id, project_id)}assets/{asset_id}") + "/"


def studio_asset_private_prefix(user_id: UUID, project_id: UUID, asset_id: UUID) -> str:
    return validate_key(f"{studio_private_prefix(user_id, project_id)}assets/{asset_id}") + "/"


def studio_original_key(user_id: UUID, project_id: UUID, asset_id: UUID, ext: str) -> str:
    return validate_key(f"{studio_asset_private_prefix(user_id, project_id, asset_id)}original.{extension(ext)}")


def studio_imported_key(user_id: UUID, project_id: UUID, asset_id: UUID, ext: str) -> str:
    return validate_key(f"{studio_asset_media_prefix(user_id, project_id, asset_id)}source.{extension(ext)}")


def studio_transcript_key(user_id: UUID, project_id: UUID, asset_id: UUID) -> str:
    return validate_key(f"{studio_asset_media_prefix(user_id, project_id, asset_id)}transcript.json")


def studio_proxy_key(user_id: UUID, project_id: UUID, asset_id: UUID, ext: str) -> str:
    return validate_key(f"{studio_asset_media_prefix(user_id, project_id, asset_id)}proxy.{extension(ext)}")


def studio_poster_key(user_id: UUID, project_id: UUID, asset_id: UUID) -> str:
    return validate_key(f"{studio_asset_media_prefix(user_id, project_id, asset_id)}poster.jpg")


def studio_thumbnails_key(user_id: UUID, project_id: UUID, asset_id: UUID) -> str:
    return validate_key(f"{studio_asset_media_prefix(user_id, project_id, asset_id)}thumbnails.jpg")


def studio_waveform_key(user_id: UUID, project_id: UUID, asset_id: UUID) -> str:
    return validate_key(f"{studio_asset_media_prefix(user_id, project_id, asset_id)}waveform.json")


def studio_export_prefix(user_id: UUID, project_id: UUID, export_id: UUID) -> str:
    return validate_key(f"{studio_media_prefix(user_id, project_id)}exports/{export_id}") + "/"


def studio_export_key(user_id: UUID, project_id: UUID, export_id: UUID) -> str:
    return validate_key(f"{studio_export_prefix(user_id, project_id, export_id)}video.mp4")


def studio_export_poster_key(user_id: UUID, project_id: UUID, export_id: UUID) -> str:
    return validate_key(f"{studio_export_prefix(user_id, project_id, export_id)}poster.jpg")


def studio_export_work_prefix(export_id: UUID) -> str:
    return validate_key(f"{WORK_ROOT}/{STUDIO_EXPORT_SEGMENT}/{export_id}") + "/"


def studio_export_work_key(export_id: UUID, name: str) -> str:
    return validate_key(f"{studio_export_work_prefix(export_id)}{segment(name)}")
