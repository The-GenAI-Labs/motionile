import re
from uuid import uuid4

from motionile.engine.ai.captions import CaptionLimits
from motionile.engine.ai.guardrails import GuardResult, InputKind, PolicyCode
from motionile.engine.ai.llm.models import CallContext
from motionile.engine.ai.material import PostMaterial, SceneMaterial, SourceMaterial

CHUNK = "5d1c5a1e-3b0f-4a52-9a1f-0b7d6f1f2e11"
PASSAGE = (
    "A load balancer sits in front of several servers and hands each incoming request to one of them so that "
    "no single machine has to carry the whole traffic of the site at once."
)
CONTEXT = CallContext(uuid4(), uuid4(), "caption_generate", "captions:test")


def scene(  # noqa: PLR0913
    scene_id: str,
    position: int,
    narration: str,
    *,
    start_ms: int,
    duration_ms: int = 15_000,
    code_lines: tuple[str, ...] = (),
    citations: tuple[str, ...] = (),
    sources_card: bool = False,
) -> SceneMaterial:
    return SceneMaterial(
        scene_id=scene_id,
        position=position,
        goal=f"Goal of {scene_id}",
        narration=narration,
        start_ms=start_ms,
        duration_ms=duration_ms,
        on_screen_text=code_lines or ("Browser", "Server"),
        key_terms=("request",),
        code_lines=code_lines,
        citations=citations,
        is_sources_card=sources_card,
    )


def material(*, cited: bool = False, with_code: bool = False) -> PostMaterial:
    cites = (CHUNK,) if cited else ()
    code = ("def handle(request):", "    return respond(request)") if with_code else ()
    scenes = (
        scene(
            "hook",
            0,
            "Every website visit starts with a short conversation between a browser and a server.",
            start_ms=0,
        ),
        scene(
            "route",
            1,
            "The request travels through several routers before it reaches the right machine.",
            start_ms=15_000,
            citations=cites,
        ),
        scene(
            "handle",
            2,
            "The server reads the request and writes a response that the browser can show.",
            start_ms=30_000,
            code_lines=code,
        ),
        scene("recap", 3, "In the end the page appears in front of you within a blink.", start_ms=45_000),
    )
    sources = (SourceMaterial(CHUNK, "Load balancing guide", "https://example.org/guide", "Basics", PASSAGE),)
    return PostMaterial(
        title="How a request travels",
        summary="A request goes from a browser to a server and back.",
        language="en",
        audience_level="beginner",
        scenes=scenes,
        sources=sources if cited else (),
    )


def byte_length(text: str) -> int:
    return len(text.encode("utf-8"))


def character_length(text: str) -> int:
    return len(text)


def limits(
    platform: str = "x",
    *,
    caption_max: int = 280,
    title_max: int | None = None,
    hashtag_max: int | None = None,
    counting: str = "characters",
) -> CaptionLimits:
    return CaptionLimits(
        platform=platform,
        caption_max=caption_max,
        count=byte_length if counting == "bytes" else character_length,
        counting=counting,
        title_max=title_max,
        hashtag_max=hashtag_max,
    )


class RecordingGuard:
    def __init__(self, refuse: bool = False) -> None:
        self.refuse = refuse
        self.checked: list[tuple[str, InputKind, str]] = []

    async def check(self, text: str, context: CallContext, kind: InputKind) -> GuardResult:
        self.checked.append((text, kind, context.stage))
        return GuardResult.refuse(PolicyCode.PROMPT_INJECTION) if self.refuse else GuardResult.allow()


BOUNDARY_ATTRIBUTE = re.compile(r' boundary="[A-Za-z0-9_-]{22}"')
BOUNDARY_LINE = re.compile(r"^dataBoundary: [A-Za-z0-9_-]{22}\n", re.MULTILINE)


def unbounded(block: str) -> str:
    return BOUNDARY_LINE.sub("", BOUNDARY_ATTRIBUTE.sub("", block))
