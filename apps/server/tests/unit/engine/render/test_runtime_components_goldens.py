import re

import pytest
from tests.component_goldens import (
    ALL_ASPECTS,
    COMPONENT_GOLDENS,
    COMPOSITION_FILE,
    GOLDEN_ROOT,
    NARRATION_FILE,
    SCENES_FILE,
    SEED_ROOT,
    component_names,
    load_component_golden,
    runtime_asset_payload,
)

from motionile.engine.ai.scenes.static_checks import check_job_budget, check_scene_module
from motionile.engine.render.runtime.components import load_component_catalog
from motionile.engine.render.sanitize import sanitize_composition


def test_the_component_golden_directories_are_exactly_the_groups() -> None:
    assert sorted(path.name for path in GOLDEN_ROOT.iterdir() if path.is_dir()) == sorted(COMPONENT_GOLDENS)
    for name in COMPONENT_GOLDENS:
        files = {path.name for path in (GOLDEN_ROOT / name).iterdir()}
        assert files == {SCENES_FILE, NARRATION_FILE, COMPOSITION_FILE}


def test_every_catalog_component_appears_in_a_golden() -> None:
    goldens = [load_component_golden(name) for name in COMPONENT_GOLDENS]

    assert component_names(goldens) == set(load_component_catalog().names())


@pytest.mark.parametrize("name", COMPONENT_GOLDENS)
def test_the_committed_composition_equals_the_composer_output(name: str) -> None:
    golden = load_component_golden(name)

    assert golden.committed_html() == golden.compose(), (
        "Regenerate with: uv run python -c "
        '"from tests.component_goldens import write_component_goldens; write_component_goldens()"'
    )


@pytest.mark.parametrize("name", COMPONENT_GOLDENS)
def test_every_golden_scene_passes_the_static_checks_and_budgets(name: str) -> None:
    golden = load_component_golden(name)

    findings = [finding for module in golden.modules for finding in check_scene_module(module)]

    assert findings == []
    assert check_job_budget(list(golden.modules)) == []


@pytest.mark.parametrize("name", COMPONENT_GOLDENS)
def test_a_golden_is_clean_for_the_sanitizer_and_covers_every_aspect(name: str) -> None:
    golden = load_component_golden(name)
    html = golden.committed_html()

    result = sanitize_composition(html, scene_ids=golden.scene_ids)

    assert result.findings == ()
    assert re.findall(r'data-scene="([^"]+)"', html) == golden.scene_ids
    assert golden.storyboard().aspects == ALL_ASPECTS
    assert html.count("Motionile.composition(") == 1
    assert "https://runtime.motionile.local/v1.2/" in html
    assert [scene.id for scene in golden.narration().scenes] == golden.scene_ids


@pytest.mark.parametrize("name", COMPONENT_GOLDENS)
def test_the_runtime_assets_a_golden_names_are_seeded(name: str) -> None:
    golden = load_component_golden(name)

    for slug in golden.runtime_assets:
        assert (SEED_ROOT / slug).is_dir()
        assert runtime_asset_payload(slug).body


def test_the_branded_golden_ends_on_the_end_card_component() -> None:
    golden = load_component_golden("media")
    html = golden.committed_html()

    assert golden.branded
    assert golden.scene_ids[-1] == "brand-outro"
    assert "Motionile.templates.endCard(ctx);" in html
    assert "https://runtime.motionile.local/v1.2/components/layout.js" in html
