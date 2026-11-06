from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Protocol, runtime_checkable

from motionile.core.ids import new_id
from motionile.engine.audio.cache_key import normalize_text, tts_cache_key
from motionile.engine.audio.models import SynthesisOptions, SynthesisResult, VoiceRef, WordTiming
from motionile.engine.audio.providers.base import TTSProvider
from motionile.engine.audio.timing import clamp_words
from motionile.engine.brand.pronunciation import (
    DictionaryLocator,
    PronunciationPlan,
    SubstitutedText,
    apply_substitutions,
    matching_terms,
    remap_words,
)


class EmptyNarrationTextError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class CachedSynthesis:
    cache_key: bytes
    provider: str
    model: str
    audio: bytes = field(repr=False)
    content_type: str
    duration_ms: int
    words: tuple[WordTiming, ...]
    characters: int


@dataclass(frozen=True, slots=True)
class NewCacheEntry:
    cache_key: bytes
    provider: str
    voice: VoiceRef
    result: SynthesisResult


@dataclass(frozen=True, slots=True)
class SynthesisUsage:
    cache_key: bytes
    nonce: str
    provider: str
    model: str
    characters: int
    cost_micros_usd: int


@dataclass(frozen=True, slots=True)
class NarratedAudio:
    cache_key: bytes
    provider: str
    model: str
    audio: bytes = field(repr=False)
    content_type: str
    duration_ms: int
    words: tuple[WordTiming, ...]
    characters: int
    cache_hit: bool


class SynthesisCache(Protocol):
    async def get(self, cache_key: bytes) -> CachedSynthesis | None: ...

    async def put(self, entry: NewCacheEntry) -> CachedSynthesis: ...

    async def touch(self, cache_key: bytes) -> None: ...


class UsageSink(Protocol):
    async def record(self, usage: SynthesisUsage) -> None: ...


@runtime_checkable
class DictionaryTTS(Protocol):
    name: str
    model: str

    async def synthesize_with_dictionary(
        self, text: str, voice: VoiceRef, options: SynthesisOptions, locator: DictionaryLocator
    ) -> SynthesisResult: ...


@dataclass(frozen=True, slots=True)
class SpeechRoute:
    text: str
    fingerprint: str | None = None
    locator: DictionaryLocator | None = None
    substituted: SubstitutedText | None = None


def usable_dictionary(provider: TTSProvider, plan: PronunciationPlan, text: str) -> DictionaryLocator | None:
    locator = plan.dictionary
    if locator is None or not isinstance(provider, DictionaryTTS):
        return None
    if locator.provider != provider.name or locator.model != provider.model:
        return None
    return locator if matching_terms(text, plan.entries) else None


def speech_route(provider: TTSProvider, text: str, plan: PronunciationPlan | None) -> SpeechRoute:
    if plan is None or plan.is_empty:
        return SpeechRoute(text)
    locator = usable_dictionary(provider, plan, text)
    if locator is not None:
        return SpeechRoute(text, locator.fingerprint, locator=locator)
    substituted = apply_substitutions(text, plan.entries)
    if not substituted.changed:
        return SpeechRoute(text)
    return SpeechRoute(substituted.spoken, substituted.fingerprint, substituted=substituted)


def restored(result: SynthesisResult, substituted: SubstitutedText) -> SynthesisResult:
    words = remap_words(substituted, result.words, result.duration_ms)
    return replace(result, words=clamp_words(words, result.duration_ms))


def new_nonce() -> str:
    return new_id().hex


def narrated_from(entry: CachedSynthesis, *, cache_hit: bool) -> NarratedAudio:
    return NarratedAudio(
        cache_key=entry.cache_key,
        provider=entry.provider,
        model=entry.model,
        audio=entry.audio,
        content_type=entry.content_type,
        duration_ms=entry.duration_ms,
        words=entry.words,
        characters=entry.characters,
        cache_hit=cache_hit,
    )


class CachedSynthesizer:
    def __init__(
        self, provider: TTSProvider, cache: SynthesisCache, usage: UsageSink, nonce: Callable[[], str] = new_nonce
    ) -> None:
        self._provider = provider
        self._cache = cache
        self._usage = usage
        self._nonce = nonce

    async def synthesize(
        self, text: str, voice: VoiceRef, options: SynthesisOptions, pronunciation: PronunciationPlan | None = None
    ) -> NarratedAudio:
        normalized = normalize_text(text)
        if not normalized:
            raise EmptyNarrationTextError("the narration text is empty")
        route = speech_route(self._provider, normalized, pronunciation)
        cache_key = tts_cache_key(
            self._provider.name, self._provider.model, voice.provider_voice_id, normalized, options, route.fingerprint
        )
        cached = await self._cache.get(cache_key)
        if cached is not None:
            await self._cache.touch(cache_key)
            return narrated_from(cached, cache_hit=True)
        nonce = self._nonce()
        result = await self._call_provider(route, voice, options)
        await self._usage.record(
            SynthesisUsage(
                cache_key, nonce, self._provider.name, result.model, result.characters, result.cost_micros_usd
            )
        )
        stored = await self._cache.put(NewCacheEntry(cache_key, self._provider.name, voice, result))
        return narrated_from(stored, cache_hit=False)

    async def _call_provider(self, route: SpeechRoute, voice: VoiceRef, options: SynthesisOptions) -> SynthesisResult:
        provider = self._provider
        if route.locator is not None and isinstance(provider, DictionaryTTS):
            return await provider.synthesize_with_dictionary(route.text, voice, options, route.locator)
        result = await provider.synthesize(route.text, voice, options)
        return restored(result, route.substituted) if route.substituted is not None else result
