from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from pydantic import JsonValue

from motionile.modules.publishing.domain import (
    ARTICLE_PLATFORMS,
    DEFAULT_EMBED_PLATFORM,
    EMBEDDABLE_VIDEO_PLATFORMS,
    Platform,
)

EMBED_VIDEO_SETTING = "embedVideo"
EMBED_PLATFORM_SETTING = "embedPlatform"


@dataclass(frozen=True, slots=True)
class PlannedTarget:
    id: UUID
    platform: Platform
    settings: Mapping[str, JsonValue]


def wants_embedded_video(platform: Platform, settings: Mapping[str, JsonValue]) -> bool:
    return platform in ARTICLE_PLATFORMS and settings.get(EMBED_VIDEO_SETTING) is not False


def embed_platform(settings: Mapping[str, JsonValue]) -> Platform:
    chosen = settings.get(EMBED_PLATFORM_SETTING)
    if isinstance(chosen, str):
        try:
            candidate = Platform(chosen)
        except ValueError:
            return DEFAULT_EMBED_PLATFORM
        if candidate in EMBEDDABLE_VIDEO_PLATFORMS:
            return candidate
    return DEFAULT_EMBED_PLATFORM


def dependencies_for(targets: Sequence[PlannedTarget]) -> dict[UUID, list[UUID]]:
    first_by_platform: dict[Platform, UUID] = {}
    for target in targets:
        first_by_platform.setdefault(target.platform, target.id)
    resolved: dict[UUID, list[UUID]] = {}
    for target in targets:
        resolved[target.id] = []
        if not wants_embedded_video(target.platform, target.settings):
            continue
        video = first_by_platform.get(embed_platform(target.settings))
        if video is not None and video != target.id:
            resolved[target.id].append(video)
    return resolved
