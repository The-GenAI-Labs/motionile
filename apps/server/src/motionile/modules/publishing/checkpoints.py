import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast
from uuid import UUID

from motionile.modules.publishing.providers import JsonValue, UploadHandle

RENDER_KEY = "render"
EMBED_KEY = "embed"
UPLOAD_KEY = "upload"
POST_KEY = "post"
WARNINGS_KEY = "warnings"
STARTED_KEY = "startedAt"
CODE_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,59}$")
MAX_WARNINGS = 10


@dataclass(frozen=True, slots=True)
class Embed:
    url: str | None = None
    canonical_url: str | None = None
    source: str | None = None


def section(state: Mapping[str, Any], key: str) -> dict[str, object] | None:
    raw: object = state.get(key)
    return cast("dict[str, object]", raw) if isinstance(raw, dict) else None


def text_of(values: dict[str, object] | None, key: str) -> str | None:
    value = values.get(key) if values is not None else None
    return value if isinstance(value, str) else None


def render_id_of(state: Mapping[str, Any]) -> UUID | None:
    raw = text_of(section(state, RENDER_KEY), "renderId")
    if raw is None:
        return None
    try:
        return UUID(raw)
    except ValueError:
        return None


def embed_of(state: Mapping[str, Any]) -> Embed:
    values = section(state, EMBED_KEY)
    return Embed(text_of(values, "url"), text_of(values, "canonicalUrl"), text_of(values, "source"))


def post_id_of(state: Mapping[str, Any]) -> str | None:
    return text_of(section(state, POST_KEY), "externalPostId")


def warning_codes(values: Mapping[str, Any]) -> list[str]:
    raw: object = values.get(WARNINGS_KEY)
    if not isinstance(raw, list):
        return []
    codes = [item for item in cast("list[object]", raw) if isinstance(item, str) and CODE_PATTERN.fullmatch(item)]
    return list(dict.fromkeys(codes))[:MAX_WARNINGS]


def started_at_of(state: Mapping[str, Any]) -> datetime | None:
    raw: object = state.get(STARTED_KEY)
    if not isinstance(raw, str):
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def upload_handle_of(state: Mapping[str, Any]) -> UploadHandle | None:
    values = section(state, UPLOAD_KEY)
    if values is None:
        return None
    return UploadHandle.from_state(cast("dict[str, JsonValue]", values))
