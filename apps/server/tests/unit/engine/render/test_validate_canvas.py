import io
from dataclasses import dataclass, field, replace
from typing import Any

from PIL import Image, ImageDraw

from motionile.engine.render.models import Aspect, ValidationIssue
from motionile.engine.render.sandbox import CompositionInfo
from motionile.engine.render.synthetic import SyntheticScene, build_synthetic_narration
from motionile.engine.render.validate import (
    CANVAS_ONLY_STYLE,
    FRAME_MS,
    CanvasItem,
    CanvasRecord,
    CanvasSample,
    Probe,
    Rect,
    Rgba,
    SampleContext,
    TextItem,
    ValidationRun,
    analyze_canvas,
    canvas_issues,
    canvas_region,
    layout_issues,
    parse_probe,
    validate_scene,
)

CANVAS_RECT = Rect(100, 100, 400, 200)
CANVAS = CanvasItem(
    index=0,
    selector="canvas",
    scene="a",
    rect=CANVAS_RECT,
    opacity=1.0,
    visible=True,
    adapter="three",
    static=False,
)
TEXT_RECT = Rect(150, 150, 200, 40)
TEXT = TextItem(
    index=0,
    selector="#t",
    scene="a",
    rect=TEXT_RECT,
    line_rects=(TEXT_RECT,),
    element_rect=TEXT_RECT,
    font_size_px=40,
    font_weight=400,
    fill=Rgba(255, 255, 255, 1.0),
    clip_text=False,
    opacity=1.0,
    visible=True,
    overflow_x=0,
    overflow_y=0,
    important=False,
    text="label",
)
NARRATION = build_synthetic_narration([SyntheticScene("a", "one two three four five six seven eight")])
PROBE_SCRIPT = "probe()"


def picture(fill: tuple[int, int, int], square: tuple[int, int, int] | None = None, offset: int = 0) -> bytes:
    image = Image.new("RGB", (640, 360), (8, 8, 8))
    draw = ImageDraw.Draw(image)
    draw.rectangle((100, 100, 500, 300), fill=fill)
    if square is not None:
        draw.rectangle((150 + offset, 150, 200 + offset, 200), fill=square)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def sample(time_ms: int, png: bytes) -> CanvasSample:
    found = analyze_canvas(png, [CANVAS], time_ms)
    assert found is not None
    return found


def codes(issues: list[ValidationIssue]) -> list[str]:
    return [issue.code for issue in issues]


def test_the_canvas_region_is_the_union_clipped_to_the_viewport() -> None:
    other = replace(CANVAS, rect=Rect(-50, 250, 100, 500))

    assert canvas_region([CANVAS, other], 640, 360) == (0, 100, 501, 360)
    assert canvas_region([], 640, 360) is None
    assert canvas_region([replace(CANVAS, rect=Rect(700, 0, 10, 10))], 640, 360) is None


def test_uniform_canvas_crops_are_blank_and_drawn_ones_are_not() -> None:
    assert sample(0, picture((8, 8, 8))).blank is True
    assert sample(0, picture((40, 60, 200), (255, 255, 255))).blank is False


def test_a_canvas_blank_at_every_sample_is_an_error() -> None:
    record = CanvasRecord(samples=[sample(time, picture((8, 8, 8))) for time in (50, 500, 950)], adapters={"three"})

    issues = canvas_issues("a", Aspect.LANDSCAPE, record)

    assert codes(issues) == ["canvas_blank"]
    assert issues[0].severity == "error"
    assert issues[0].detail == {"adapters": ["three"], "samples": 3}
    assert issues[0].time_ms == 500


def test_a_canvas_that_never_changes_is_a_static_warning() -> None:
    still = picture((40, 60, 200), (255, 255, 255))
    record = CanvasRecord(samples=[sample(time, still) for time in (50, 500, 950)], static=False)

    issues = canvas_issues("a", Aspect.SQUARE, record)

    assert codes(issues) == ["canvas_static"]
    assert issues[0].severity == "warning"


def test_declared_static_canvases_and_moving_ones_pass() -> None:
    still = picture((40, 60, 200), (255, 255, 255))
    declared = CanvasRecord(samples=[sample(time, still) for time in (50, 500, 950)], static=True)
    moving = CanvasRecord(
        samples=[
            sample(time, picture((40, 60, 200), (255, 255, 255), offset)) for time, offset in ((0, 0), (1, 40), (2, 80))
        ],
        static=False,
    )

    assert canvas_issues("a", Aspect.LANDSCAPE, declared) == []
    assert canvas_issues("a", Aspect.LANDSCAPE, moving) == []
    assert canvas_issues("a", Aspect.LANDSCAPE, CanvasRecord()) == []


def test_low_contrast_text_over_a_canvas_has_its_own_code() -> None:
    context = SampleContext(Aspect.LANDSCAPE, "a", 100)
    over = Probe((TEXT,), (), canvases=(CANVAS,))
    beside = Probe(
        (replace(TEXT, rect=Rect(600, 600, 100, 40), line_rects=(Rect(600, 600, 100, 40),)),), (), canvases=(CANVAS,)
    )

    assert codes(layout_issues(over, frozenset(), context, Aspect.LANDSCAPE.spec, {0: 1.2})) == ["canvas_contrast_low"]
    assert codes(layout_issues(beside, frozenset(), context, Aspect.LANDSCAPE.spec, {0: 1.2})) == ["contrast_low"]
    assert codes(layout_issues(Probe((TEXT,), ()), frozenset(), context, Aspect.LANDSCAPE.spec, {0: 1.2})) == [
        "contrast_low"
    ]


def test_canvases_are_parsed_and_filtered_by_scene() -> None:
    raw = {
        "texts": [],
        "important": [],
        "canvases": [
            {
                "index": 0,
                "selector": "canvas",
                "scene": "a",
                "rect": {"x": 1, "y": 2, "width": 3, "height": 4},
                "opacity": 1,
                "visible": True,
                "adapter": "pixi",
                "static": True,
            },
            {
                "index": 1,
                "selector": "canvas:nth-of-type(2)",
                "scene": "b",
                "rect": {"x": 0, "y": 0, "width": 0, "height": 0},
                "opacity": 1,
                "visible": True,
            },
        ],
    }

    probe = parse_probe(raw)

    assert probe.canvases[0] == CanvasItem(0, "canvas", "a", Rect(1, 2, 3, 4), 1.0, True, "pixi", True)
    assert probe.scene_canvases("a") == (probe.canvases[0],)
    assert probe.scene_canvases("b") == ()
    assert parse_probe({"texts": [], "important": []}).canvases == ()


@dataclass
class ScriptedPage:
    probe: dict[str, Any]
    pictures: list[bytes]
    composition: CompositionInfo | None = None
    styles: list[str] = field(default_factory=list[str])
    screenshots: int = 0

    async def settle_at(self, time_ms: float) -> None:  # noqa: ARG002
        return None

    async def capture_at(self, time_ms: float) -> bytes:  # noqa: ARG002
        return self.pictures[0]

    async def screenshot(self) -> bytes:
        self.screenshots += 1
        return self.pictures[min(self.screenshots - 1, len(self.pictures) - 1)]

    async def evaluate(self, expression: str, argument: object = None, *, what: str = "") -> Any:  # noqa: ARG002
        if isinstance(argument, str):
            self.styles.append(argument)
        return self.probe if expression == PROBE_SCRIPT else None

    async def close(self) -> None:
        return None


def canvas_probe(adapter: str = "three") -> dict[str, Any]:
    return {
        "texts": [],
        "important": [],
        "canvases": [
            {
                "index": 0,
                "selector": "canvas",
                "scene": "a",
                "rect": {"x": 100, "y": 100, "width": 400, "height": 200},
                "opacity": 1,
                "visible": True,
                "adapter": adapter,
                "static": False,
            }
        ],
    }


async def test_a_blank_canvas_scene_is_reported_by_the_validator() -> None:
    page = ScriptedPage(canvas_probe(), [picture((8, 8, 8))])
    run = ValidationRun(narration=NARRATION, frame_ms=FRAME_MS, should_cancel=None, script=PROBE_SCRIPT)

    await validate_scene(page, run, NARRATION.scenes[0], Aspect.LANDSCAPE)

    assert "canvas_blank" in codes(run.issues)
    assert page.styles.count(CANVAS_ONLY_STYLE) == 3
    assert run.canvases == {}


async def test_scenes_without_adapter_canvases_take_no_canvas_screenshots() -> None:
    probe: dict[str, Any] = {"texts": [], "important": []}
    page = ScriptedPage(probe, [picture((40, 60, 200), (255, 255, 255))])
    run = ValidationRun(narration=NARRATION, frame_ms=FRAME_MS, should_cancel=None, script=PROBE_SCRIPT)

    await validate_scene(page, run, NARRATION.scenes[0], Aspect.LANDSCAPE)

    assert CANVAS_ONLY_STYLE not in page.styles
    assert not any(code.startswith("canvas_") for code in codes(run.issues))
