from collections.abc import Mapping
from functools import partial
from typing import Final

from pydantic import JsonValue

from motionile.engine.ai.captions import CaptionLimits
from motionile.modules.publishing.counting import count_text
from motionile.modules.publishing.domain import CountingMethod
from motionile.modules.publishing.models import PlatformSpec

TONE_SETTING: Final = "tone"
MAX_TONE_CHARS: Final = 120
MAX_INSTRUCTION_CHARS: Final = 1_000


def limits_of(spec: PlatformSpec) -> CaptionLimits:
    method = CountingMethod(spec.counting_method)
    return CaptionLimits(
        platform=spec.platform,
        caption_max=spec.caption_max_chars,
        count=partial(count_text, method),
        counting=method.value,
        title_max=spec.title_max_chars,
        hashtag_max=spec.hashtag_max,
    )


def tone_of(settings: Mapping[str, JsonValue] | None) -> str | None:
    value = (settings or {}).get(TONE_SETTING)
    if not isinstance(value, str):
        return None
    tone = " ".join(value.split())[:MAX_TONE_CHARS]
    return tone or None


def instructions_of(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.strip()[:MAX_INSTRUCTION_CHARS]
    return text or None
