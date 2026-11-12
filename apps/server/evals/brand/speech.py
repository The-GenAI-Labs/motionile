from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from motionile.engine.audio.cache_key import normalize_text
from motionile.engine.audio.models import SynthesisOptions, VoiceRef
from motionile.engine.audio.providers.fake import FakeTTSProvider
from motionile.engine.audio.synthesis import (
    CachedSynthesis,
    CachedSynthesizer,
    NewCacheEntry,
    SynthesisUsage,
)
from motionile.engine.brand.pronunciation import PronunciationPlan, matching_terms
from motionile.engine.brand.types import Pronunciation

EVAL_VOICE: Final = "eval-voice"


class MemoryCache:
    def __init__(self) -> None:
        self._entries: dict[bytes, CachedSynthesis] = {}

    async def get(self, cache_key: bytes) -> CachedSynthesis | None:
        return self._entries.get(cache_key)

    async def put(self, entry: NewCacheEntry) -> CachedSynthesis:
        result = entry.result
        stored = CachedSynthesis(
            cache_key=entry.cache_key,
            provider=entry.provider,
            model=result.model,
            audio=result.audio,
            content_type=result.content_type,
            duration_ms=result.duration_ms,
            words=tuple(result.words),
            characters=result.characters,
        )
        self._entries[entry.cache_key] = stored
        return stored

    async def touch(self, cache_key: bytes) -> None:
        del cache_key


class DiscardedUsage:
    async def record(self, usage: SynthesisUsage) -> None:
        del usage


@dataclass(frozen=True, slots=True)
class SpokenLine:
    applied: bool


async def spoken_correctly(narration: str, entries: Sequence[Pronunciation], language: str) -> SpokenLine:
    provider = FakeTTSProvider()
    synthesizer = CachedSynthesizer(provider, MemoryCache(), DiscardedUsage())
    voice = VoiceRef(provider=provider.name, provider_voice_id=EVAL_VOICE, language=language)
    options = SynthesisOptions(language=language)
    plain = await synthesizer.synthesize(narration, voice, options)
    planned = await synthesizer.synthesize(narration, voice, options, PronunciationPlan(entries=list(entries)))
    spoken = provider.calls[-1][0]
    matched = matching_terms(normalize_text(narration), entries)
    aliases = [entries[match.entry_index].spoken_as for match in matched]
    original_words = normalize_text(narration).split()
    applied = (
        bool(matched)
        and all(alias is not None and alias in spoken for alias in aliases)
        and not matching_terms(spoken, entries)
        and [word.text for word in planned.words] == original_words
        and planned.cache_key != plain.cache_key
    )
    return SpokenLine(applied)
