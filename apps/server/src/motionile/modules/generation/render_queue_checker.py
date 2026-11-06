from collections.abc import Sequence
from typing import Any, Final
from uuid import UUID

from pydantic import JsonValue

from motionile.engine.ai.ports import CompositionCheck, CompositionIssue, CompositionMedia, SampledFrame
from motionile.engine.audio.narration_models import NarrationDocument, NarrationScene, NarrationWord
from motionile.engine.brand import BrandTokens
from motionile.engine.render.media import BRAND_INTRO_SCENE_ID, BRAND_OUTRO_SCENE_ID
from motionile.engine.render.models import Aspect, InvalidCompositionError, ValidationIssue, ValidationReport
from motionile.modules.generation.ports import CompositionCheckGateway
from motionile.modules.media import CompositionCheckRequest

SELECTOR_KEY: Final = "selector"


def issue_of(issue: ValidationIssue) -> CompositionIssue:
    detail: dict[str, JsonValue] = dict(issue.detail)
    if issue.selector is not None:
        detail[SELECTOR_KEY] = issue.selector
    return CompositionIssue(
        code=issue.code,
        severity=issue.severity,
        kind=issue.kind,
        message=issue.message,
        scene_id=issue.scene,
        aspect=issue.aspect,
        time_ms=issue.time_ms,
        detail=detail,
    )


def report_summary(report: ValidationReport) -> dict[str, JsonValue]:
    return {"version": report.version, "stats": report.stats.model_dump(mode="json", by_alias=True)}


def shifted_words(words: Sequence[NarrationWord], offset_ms: int) -> tuple[NarrationWord, ...]:
    return tuple(
        word.model_copy(update={"start_ms": word.start_ms + offset_ms, "end_ms": word.end_ms + offset_ms})
        for word in words
    )


def silent(scene_id: str, index: int, start_ms: int, duration_ms: int) -> NarrationScene:
    return NarrationScene(id=scene_id, index=index, start_ms=start_ms, duration_ms=duration_ms, text="", words=())


def with_brand_scenes(narration: NarrationDocument, brand: BrandTokens | None) -> NarrationDocument:
    intro_ms = brand.intro.duration_ms if brand is not None and brand.intro.enabled else 0
    outro_ms = brand.end_card.duration_ms if brand is not None and brand.end_card.enabled else 0
    if not intro_ms and not outro_ms:
        return narration
    scenes: list[NarrationScene] = []
    if intro_ms:
        scenes.append(silent(BRAND_INTRO_SCENE_ID, 0, 0, intro_ms))
    for scene in narration.scenes:
        scenes.append(
            scene.model_copy(
                update={
                    "index": len(scenes),
                    "start_ms": scene.start_ms + intro_ms,
                    "words": shifted_words(scene.words, intro_ms),
                }
            )
        )
    end_ms = narration.total_duration_ms + intro_ms
    if outro_ms:
        scenes.append(silent(BRAND_OUTRO_SCENE_ID, len(scenes), end_ms, outro_ms))
    return NarrationDocument(total_duration_ms=end_ms + outro_ms, scenes=tuple(scenes))


class RenderQueueChecker:
    def __init__(self, job_id: UUID, gateway: CompositionCheckGateway, owner_id: UUID | None = None) -> None:
        self._job_id = job_id
        self._gateway = gateway
        self._owner_id = owner_id

    def _media(self, media: CompositionMedia | None) -> dict[str, Any] | None:
        if media is None or self._owner_id is None or not media.needs_runtime_one_one:
            return None
        return {"owner_id": self._owner_id, "brand": media.brand, "credits": media.credits, "assets": media.assets}

    def _request(
        self,
        html: str,
        narration: NarrationDocument,
        aspects: Sequence[str],
        *,
        want_frames: bool,
        media: CompositionMedia | None,
    ) -> CompositionCheckRequest:
        brand = media.brand if media is not None else None
        return CompositionCheckRequest.model_validate(
            {
                "html": html,
                "narration": with_brand_scenes(narration, brand),
                "aspects": tuple(Aspect(aspect) for aspect in aspects),
                "want_frames": want_frames,
                "media": self._media(media),
            }
        )

    async def check(
        self,
        html: str,
        narration: NarrationDocument,
        aspects: Sequence[str],
        *,
        media: CompositionMedia | None = None,
    ) -> CompositionCheck:
        request = self._request(html, narration, aspects, want_frames=False, media=media)
        outcome = await self._gateway.run(self._job_id, request)
        return CompositionCheck(
            valid=outcome.report.valid,
            issues=tuple(issue_of(issue) for issue in outcome.report.issues),
            report=report_summary(outcome.report),
        )

    async def sample_frames(
        self,
        html: str,
        narration: NarrationDocument,
        aspects: Sequence[str],
        *,
        media: CompositionMedia | None = None,
    ) -> list[SampledFrame]:
        request = self._request(html, narration, aspects, want_frames=True, media=media)
        outcome = await self._gateway.run(self._job_id, request)
        if not outcome.frames and outcome.report.errors:
            raise InvalidCompositionError(outcome.report.errors)
        return [
            SampledFrame(scene_id=frame.scene_id, aspect=frame.aspect, time_ms=frame.time_ms, png=frame.png)
            for frame in outcome.frames
        ]
