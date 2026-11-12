from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import Clock
from motionile.core.storage.base import Storage
from motionile.engine.audio.models import SynthesisOptions, VoiceRef
from motionile.engine.audio.providers.base import ProviderError
from motionile.engine.audio.synthesis import NarratedAudio
from motionile.engine.brand import Pronunciation
from motionile.engine.brand.pronunciation import PronunciationPlan, apply_substitutions
from motionile.engine.safety import SubjectType, TextSubject
from motionile.modules.brand.exceptions import PronunciationPreviewUnavailableError
from motionile.modules.brand.repository import Transaction
from motionile.modules.brand.safety import SafetyFactory, require_allowed
from motionile.modules.brand.schemas import PreviewMethod, PronunciationPreviewRequest, PronunciationPreviewView
from motionile.modules.media import ResolvedVoice

logger = structlog.get_logger(__name__)


class VoiceResolver(Protocol):
    async def resolve_selectable(self, session: AsyncSession, user_id: UUID, voice_id: UUID) -> ResolvedVoice: ...


class PreviewSpeech(Protocol):
    def default_options(self, provider: str, language: str) -> SynthesisOptions: ...

    async def synthesize_text(  # noqa: PLR0913
        self,
        voice: VoiceRef,
        text: str,
        options: SynthesisOptions,
        *,
        user_id: UUID,
        job_id: UUID | None = None,
        pronunciation: PronunciationPlan | None = None,
    ) -> NarratedAudio: ...

    def cached_audio_key(self, result: NarratedAudio) -> str: ...


@dataclass(frozen=True, slots=True)
class PreviewDeps:
    transaction: Transaction
    safety: SafetyFactory
    voices: VoiceResolver
    speech: PreviewSpeech
    storage: Storage
    clock: Clock
    url_ttl: timedelta


def preview_text(request: PronunciationPreviewRequest) -> str:
    parts = [f"{request.term}: {request.spoken_as or ''} {request.ipa or ''}".strip()]
    if request.sample_text:
        parts.append(request.sample_text)
    return "\n".join(parts)


class PronunciationPreviewer:
    def __init__(self, deps: PreviewDeps) -> None:
        self._deps = deps

    async def preview(self, user_id: UUID, request: PronunciationPreviewRequest) -> PronunciationPreviewView:
        deps = self._deps
        subject = TextSubject(SubjectType.PRONUNCIATION, preview_text(request), user_id)
        async with deps.transaction() as session:
            verdicts = await deps.safety(session).check_texts([subject])
        require_allowed(verdicts)
        async with deps.transaction() as session:
            voice = await deps.voices.resolve_selectable(session, user_id, request.voice_id)
        entry = Pronunciation(term=request.term, spoken_as=request.spoken_as, ipa=request.ipa)
        sample = request.sample_text or request.term
        method: PreviewMethod = "substitution" if apply_substitutions(sample, [entry]).changed else "none"
        reference = VoiceRef(voice.provider, voice.provider_voice_id, voice.language)
        try:
            result = await deps.speech.synthesize_text(
                reference,
                sample,
                deps.speech.default_options(voice.provider, voice.language),
                user_id=user_id,
                pronunciation=PronunciationPlan(entries=[entry]),
            )
        except ProviderError as error:
            logger.warning("brand.pronunciation_preview_failed", code=error.code)
            raise PronunciationPreviewUnavailableError from None
        url = await deps.storage.presigned_get_url(deps.speech.cached_audio_key(result), expires_in=deps.url_ttl)
        return PronunciationPreviewView(
            audio_url=url,
            expires_at=deps.clock.now() + deps.url_ttl,
            duration_ms=result.duration_ms,
            method=method,
        )
