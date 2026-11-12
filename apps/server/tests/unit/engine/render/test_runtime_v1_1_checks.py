import pytest

from motionile.engine.render.models import Aspect, IssueCode
from motionile.engine.render.sandbox import CompositionInfo, SceneInfo, UnknownAsset, parse_composition_info
from motionile.engine.render.sanitize import sanitize_composition
from motionile.engine.render.synthetic import SyntheticScene, build_synthetic_narration
from motionile.engine.render.validate import (
    MediaItem,
    Probe,
    Rect,
    SampleContext,
    animating_keys,
    contract_issues,
    layout_issues,
    parse_probe,
)

V1 = "https://runtime.motionile.local/v1/"
V1_1 = "https://runtime.motionile.local/v1.1/"


def document(stylesheet: str, script: str, body: str = "") -> str:
    return (
        "<!doctype html><html><head>"
        f'<link rel="stylesheet" href="{stylesheet}base.css">'
        f'<script src="{script}gsap/gsap.min.js"></script>'
        f'<script src="{script}motionile.js"></script>'
        f'</head><body><main class="mo-stage"><section class="mo-scene" data-scene="one">{body}</section></main>'
        '<script>Motionile.composition({ aspects: ["16:9"], scenes: [{ id: "one", build(ctx) {} }] });</script>'
        "</body></html>"
    )


def test_a_v1_1_document_passes_the_sanitizer_and_reports_its_runtime() -> None:
    result = sanitize_composition(document(V1_1, V1_1), scene_ids=["one"])

    assert result.findings == ()
    assert result.runtime_version == "v1.1"


def test_a_v1_document_reports_its_runtime() -> None:
    assert sanitize_composition(document(V1, V1)).runtime_version == "v1"


def test_mixing_runtime_versions_is_refused() -> None:
    result = sanitize_composition(document(V1, V1_1))

    assert {finding.code for finding in result.errors} == {IssueCode.FORBIDDEN_URL.value}
    assert result.errors[0].detail["versions"] == ["v1", "v1.1"]
    assert result.runtime_version is None


@pytest.mark.parametrize(
    "markup",
    [
        '<img src="https://runtime.motionile.local/assets/0199eb00-0000-7000-8000-000000000001/x/16x9">',
        '<div style="background: url(https://runtime.motionile.local/assets/a/b/c)"></div>',
        '<img src="https://runtime.motionile.local/v1.1/../assets/a/b/c">',
    ],
)
def test_markup_cannot_reference_staged_assets_directly(markup: str) -> None:
    result = sanitize_composition(document(V1_1, V1_1, markup))

    assert IssueCode.FORBIDDEN_URL.value in {finding.code for finding in result.errors}


def info(*unknown: UnknownAsset) -> CompositionInfo:
    return CompositionInfo(
        duration_ms=1000,
        timeline_duration_ms=1000,
        aspects=("16:9",),
        scenes=(SceneInfo("one", 0, 1000, 500),),
        scene_elements=("one",),
        runtime="1.1",
        unknown_assets=unknown,
    )


def test_unknown_assets_become_contract_errors() -> None:
    narration = build_synthetic_narration((SyntheticScene("one", "One"),), padding_ms=0)
    scene = narration.scenes[0]
    composition = CompositionInfo(
        duration_ms=narration.total_duration_ms,
        timeline_duration_ms=narration.total_duration_ms,
        aspects=("16:9",),
        scenes=(SceneInfo("one", 0, scene.end_ms, scene.end_ms),),
        scene_elements=("one",),
        unknown_assets=(UnknownAsset("one", "missing-id", "image"),),
    )

    issues = contract_issues(composition, narration, Aspect.LANDSCAPE)

    assert [issue.code for issue in issues] == [IssueCode.ASSET_UNKNOWN.value]
    assert issues[0].scene == "one"
    assert issues[0].detail == {"assetId": "missing-id", "kind": "image"}


def test_composition_info_reads_the_runtime_media_report() -> None:
    parsed = parse_composition_info(
        {
            "composition": {
                "durationMs": 1000,
                "runtime": "1.1",
                "aspects": ["16:9"],
                "scenes": [{"id": "one", "startMs": 0, "endMs": 1000, "contentEndMs": 0}],
                "media": {"unknown": [{"sceneId": "one", "assetId": "x", "kind": "sequence"}], "sequences": 0},
            },
            "timelineDurationMs": 1000,
            "sceneElements": ["one"],
        }
    )

    assert parsed.runtime == "1.1"
    assert parsed.unknown_assets == (UnknownAsset("one", "x", "sequence"),)


def test_a_v1_composition_has_no_media_report() -> None:
    parsed = parse_composition_info(
        {
            "composition": {"durationMs": 1, "aspects": ["16:9"], "scenes": []},
            "timelineDurationMs": 1,
            "sceneElements": [],
        }
    )

    assert parsed.runtime is None
    assert parsed.unknown_assets == ()
    assert info().unknown_assets == ()


def media(selector: str, rect: Rect, role: str, *, opacity: float = 1.0) -> MediaItem:
    return MediaItem(0, selector, rect, opacity, visible=True, asset_id="a", role=role)


CONTEXT = SampleContext(Aspect.LANDSCAPE, "one", 500)


def media_codes(*items: MediaItem, moving: frozenset[str] = frozenset()) -> list[str]:
    probe = Probe(texts=(), important=(), media=items)
    return [issue.code for issue in layout_issues(probe, moving, CONTEXT, Aspect.LANDSCAPE.spec, {})]


def test_only_backgrounds_may_leave_the_safe_area() -> None:
    full = Rect(0, 0, 1920, 1080)
    inside = Rect(96, 64, 800, 600)

    assert media_codes(media("#bg", full, "background")) == []
    assert media_codes(media("#photo", inside, "photo")) == []
    assert media_codes(media("#photo", full, "photo")) == [IssueCode.MEDIA_SAFE_AREA_VIOLATION.value]
    assert media_codes(media("#photo", full, "photo", opacity=0.0)) == []
    assert media_codes(media("#photo", full, "photo"), moving=frozenset({"#photo"})) == []


def test_moving_media_is_detected_between_probes() -> None:
    before = Probe((), (), (media("#a", Rect(0, 0, 10, 10), "photo"),))
    after = Probe((), (), (media("#a", Rect(5, 0, 10, 10), "photo"),))
    extra = Probe((), (), ())

    assert animating_keys(before, after) == frozenset({"#a"})
    assert animating_keys(before, before) == frozenset()
    assert animating_keys(before, extra) == frozenset({"#a"})


def test_probe_parsing_reads_media_items_and_tolerates_their_absence() -> None:
    raw_item = {
        "index": 0,
        "selector": "#m",
        "rect": {"x": 1, "y": 2, "width": 3, "height": 4},
        "opacity": 1,
        "visible": True,
        "assetId": "a",
        "role": "icon",
    }

    assert parse_probe({"texts": [], "important": [], "media": [raw_item]}).media[0].role == "icon"
    assert parse_probe({"texts": [], "important": []}).media == ()
