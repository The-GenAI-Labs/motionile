import asyncio
import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Protocol

from evals.browser import SEED, downscale_png, issue_of
from evals.libraries.assets import staged_payloads
from motionile.engine.ai.ports import CompositionCheck, CompositionChecker, CompositionMedia, SampledFrame
from motionile.engine.audio.narration_models import NarrationDocument
from motionile.engine.render.models import Aspect, SandboxError, issue_from_error
from motionile.engine.render.sanitize import sanitize_composition

if TYPE_CHECKING:
    from motionile.engine.render.sandbox import RenderSandbox

FRAME_PERCENTS: Final = (20, 50, 80)


@dataclass(frozen=True, slots=True)
class CapturedFrame:
    scene_id: str
    aspect: str
    time_ms: int
    png: bytes

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.png).hexdigest()


def capture_times(narration: NarrationDocument) -> list[tuple[str, int]]:
    return [
        (scene.id, scene.start_ms + scene.duration_ms * percent // 100)
        for scene in narration.scenes
        for percent in FRAME_PERCENTS
    ]


def sanitized_html(html: str, narration: NarrationDocument) -> str:
    return sanitize_composition(html, scene_ids=[scene.id for scene in narration.scenes]).html


async def render_frames(
    sandbox: "RenderSandbox", html: str, narration: NarrationDocument, aspects: Sequence[str]
) -> list[CapturedFrame]:
    from motionile.engine.render.sandbox import PageSpec  # noqa: PLC0415

    clean = await asyncio.to_thread(sanitized_html, html, narration)
    payloads = staged_payloads(clean)
    frames: list[CapturedFrame] = []
    for aspect in aspects:
        spec = PageSpec(html=clean, narration=narration, aspect=Aspect(aspect), seed=SEED, runtime_assets=payloads)
        async with sandbox.page(spec) as page:
            for scene_id, time_ms in capture_times(narration):
                frames.append(CapturedFrame(scene_id, aspect, time_ms, await page.capture_at(time_ms)))
    return frames


def identical_share(first: Sequence[CapturedFrame], second: Sequence[CapturedFrame]) -> float:
    if not first or len(first) != len(second):
        return 0.0
    same = sum(1 for left, right in zip(first, second, strict=True) if left.digest == right.digest)
    return same / len(first)


async def sampled(frames: Sequence[CapturedFrame]) -> list[SampledFrame]:
    return [
        SampledFrame(
            scene_id=frame.scene_id,
            aspect=frame.aspect,
            time_ms=frame.time_ms,
            png=await asyncio.to_thread(downscale_png, frame.png),
        )
        for frame in frames
    ]


class FrameRenderer(Protocol):
    async def render(self, html: str, narration: NarrationDocument, aspects: Sequence[str]) -> list[CapturedFrame]: ...


class ObservedChecker(CompositionChecker, Protocol):
    @property
    def last_html(self) -> str: ...

    @property
    def last_check(self) -> CompositionCheck | None: ...


class SandboxRenderer:
    def __init__(self, sandbox: "RenderSandbox") -> None:
        self._sandbox = sandbox

    async def render(self, html: str, narration: NarrationDocument, aspects: Sequence[str]) -> list[CapturedFrame]:
        return await render_frames(self._sandbox, html, narration, aspects)


class LibraryChecker:
    def __init__(self, sandbox: "RenderSandbox") -> None:
        self._sandbox = sandbox
        self.last_html = ""
        self.last_check: CompositionCheck | None = None

    async def check(
        self,
        html: str,
        narration: NarrationDocument,
        aspects: Sequence[str],
        *,
        media: CompositionMedia | None = None,
    ) -> CompositionCheck:
        from motionile.engine.render.validate import validate_composition  # noqa: PLC0415

        del media
        sanitized = await asyncio.to_thread(
            sanitize_composition, html, scene_ids=[scene.id for scene in narration.scenes]
        )
        issues = [issue_of(finding) for finding in sanitized.findings]
        if not sanitized.errors:
            try:
                report = await validate_composition(
                    self._sandbox,
                    sanitized.html,
                    narration,
                    [Aspect(aspect) for aspect in aspects],
                    seed=SEED,
                    runtime_assets=staged_payloads(sanitized.html),
                )
            except SandboxError as error:
                issues.append(issue_of(issue_from_error(error)))
            else:
                issues.extend(issue_of(issue) for issue in report.issues)
        result = CompositionCheck(valid=not any(issue.is_blocking for issue in issues), issues=tuple(issues))
        self.last_html = html
        self.last_check = result
        return result

    async def sample_frames(
        self,
        html: str,
        narration: NarrationDocument,
        aspects: Sequence[str],
        *,
        media: CompositionMedia | None = None,
    ) -> list[SampledFrame]:
        del media
        return await sampled(await render_frames(self._sandbox, html, narration, aspects))
