from pathlib import Path
from typing import Any, cast

import pytest
import yaml

from evals.datasets import DATASETS_ROOT, DatasetError
from evals.post_datasets import ArticlesFile, CaptionsFile, load_post_datasets
from evals.selection import ARTICLES_CHANGED, CAPTIONS_CHANGED
from motionile.modules.publishing.spec_model import load_spec_directory

SEEDS = Path(__file__).resolve().parents[3] / "seeds" / "platform_specs"
DATASETS = load_post_datasets()
ALL_PLATFORMS = {
    "youtube",
    "linkedin",
    "instagram",
    "facebook",
    "threads",
    "x",
    "tiktok",
    "devto",
    "hashnode",
    "wordpress",
    "ghost",
    "blogger",
}


def document(name: str) -> dict[str, Any]:
    return cast("dict[str, Any]", yaml.safe_load((DATASETS_ROOT / name).read_text(encoding="utf-8")))


def test_the_platform_limits_equal_the_seeded_platform_specs() -> None:
    seeds = {seed.platform.value: seed for seed in load_spec_directory(SEEDS)}

    for table in (DATASETS.captions.platforms, DATASETS.articles.platforms):
        for name, limits in table.items():
            seed = seeds[name]
            assert limits.caption_max == seed.caption_max_chars, name
            assert limits.title_max == seed.title_max_chars, name
            assert limits.hashtag_max == seed.hashtag_max, name
            assert limits.counting == seed.counting_method.value, name
            assert limits.kind == seed.content_kind.value, name


def test_the_captions_cover_every_platform_spec_in_the_full_platform_cases() -> None:
    covered = {platform for case in DATASETS.captions.cases for platform in case.platforms}

    assert covered == ALL_PLATFORMS
    assert set(DATASETS.captions.platforms) == ALL_PLATFORMS
    full = [case for case in DATASETS.captions.cases if set(case.platforms) == ALL_PLATFORMS]
    assert len(full) >= 3


def test_the_article_cases_cover_every_article_platform() -> None:
    covered = {platform for case in DATASETS.articles.cases for platform in case.platforms}

    assert covered == {"devto", "hashnode", "wordpress", "ghost", "blogger"}


@pytest.mark.parametrize("name", ["captions", "articles"])
def test_every_scenario_the_suites_measure_has_a_case(name: str) -> None:
    cases = DATASETS.captions.cases if name == "captions" else DATASETS.articles.cases
    scenarios = {case.scenario for case in cases}

    assert {"standard", "numbers", "overlong", "tone", "sources", "injection", "document_injection", "refused"} <= (
        scenarios
    )
    assert any(case.scripted.copies_source for case in DATASETS.articles.cases)
    assert any(scene.code for case in DATASETS.articles.cases for scene in case.scenes)


def test_the_changed_ai_subsets_name_existing_cases() -> None:
    assert DATASETS.caption_cases(CAPTIONS_CHANGED)
    assert DATASETS.article_cases(ARTICLES_CHANGED)
    with pytest.raises(DatasetError):
        DATASETS.caption_cases(["missing-case"])


def test_the_material_of_a_case_carries_timings_code_and_source_ids() -> None:
    case = next(item for item in DATASETS.articles.cases if item.id == "code-article-01")
    material = case.material()

    assert [scene.start_ms for scene in material.scenes] == [0, 14_000, 32_000]
    assert material.scenes[1].code_lines[0] == "def search(items, target):"
    sourced = next(item for item in DATASETS.captions.cases if item.id == "sources-01").material()
    assert {source.chunk_id for source in sourced.sources} == {
        chunk for scene in sourced.scenes for chunk in scene.citations
    }


def test_case_titles_are_unique_because_the_scripted_fake_finds_a_case_by_title() -> None:
    raw = document("captions.yaml")
    raw["cases"][1]["title"] = raw["cases"][0]["title"]

    with pytest.raises(ValueError, match="unique"):
        CaptionsFile.model_validate(raw)


def test_an_injection_case_needs_its_payload_marker() -> None:
    raw = document("captions.yaml")
    injection = next(case for case in raw["cases"] if case["scenario"] == "injection")
    del injection["payloadMarker"]

    with pytest.raises(ValueError, match="payloadMarker"):
        CaptionsFile.model_validate(raw)


def test_article_cases_may_only_run_on_article_platforms() -> None:
    raw = document("articles.yaml")
    raw["cases"][0]["platforms"] = ["x"]
    raw["cases"][0]["judged"] = ["x"]
    raw["platforms"]["x"] = {"kind": "video", "captionMax": 280, "counting": "x_weighted"}

    with pytest.raises(ValueError, match="video platforms"):
        ArticlesFile.model_validate(raw)


def test_a_scene_cannot_cite_a_source_the_case_does_not_list() -> None:
    raw = document("articles.yaml")
    for scene in raw["cases"][0]["scenes"]:
        scene["cites"] = ["ghost"]

    with pytest.raises(ValueError, match="unknown source"):
        ArticlesFile.model_validate(raw)
