import shutil
from pathlib import Path

import pytest

from motionile.engine.ai.skills.loader import (
    LIBRARY_ROOT,
    MAX_SYSTEM_FILE_CHARACTERS,
    SHIPPED_SYSTEM_SKILLS,
    SkillLibraryError,
    load_library,
    load_system_skills,
    parse_system_skill,
    shipped_system_skills,
)

SELECTION_TERMS = ("three", "lottie", "d3", "katex", "pixi", "rough", "canvas2d", "noise")


def copy_library(destination: Path) -> Path:
    root = destination / "library"
    shutil.copytree(LIBRARY_ROOT, root, ignore=shutil.ignore_patterns("__pycache__"))
    return root


def test_the_system_layer_ships_only_the_library_selection_guide() -> None:
    documents = shipped_system_skills()

    assert SHIPPED_SYSTEM_SKILLS == ("library-selection",)
    assert [document.slug for document in documents] == ["library-selection"]
    assert documents[0].name == "Library selection"
    assert documents[0].characters <= MAX_SYSTEM_FILE_CHARACTERS == 8_000


def test_system_skills_are_never_part_of_the_routed_library() -> None:
    routed = {document.slug for document in load_library()}

    assert routed.isdisjoint(SHIPPED_SYSTEM_SKILLS)


def test_the_selection_guide_covers_every_registry_library_and_the_budgets() -> None:
    (guide,) = shipped_system_skills()

    for name in SELECTION_TERMS:
        assert f"`{name}`" in guide.body
    for budget in ("maxLibrariesPerScene", "maxComponentsPerScene", "sceneWeightBudget"):
        assert budget in guide.body
    assert "component" in guide.body.lower()


def test_a_missing_system_skill_is_reported(tmp_path: Path) -> None:
    root = copy_library(tmp_path)
    shutil.rmtree(root / "system" / "library-selection")

    with pytest.raises(SkillLibraryError) as raised:
        load_system_skills(root)

    assert raised.value.problems == ("system/library-selection: the shipped skill is missing",)


def test_an_unexpected_system_skill_and_a_shared_slug_are_reported(tmp_path: Path) -> None:
    root = copy_library(tmp_path)
    for slug in ("extra-guide", "physics"):
        shutil.copytree(root / "system" / "library-selection", root / "system" / slug)
        source = root / "system" / slug / "SKILL.md"
        source.write_text(
            source.read_text(encoding="utf-8").replace("name: library-selection", f"name: {slug}", 1),
            encoding="utf-8",
        )

    with pytest.raises(SkillLibraryError) as raised:
        load_system_skills(root)

    assert "system/extra-guide: the skill is not in the shipped list" in raised.value.problems
    assert "physics: the slug exists in more than one layer" in raised.value.problems


def test_a_system_skill_with_a_routed_layer_or_no_title_is_rejected() -> None:
    routed = "---\nname: library-selection\ndescription: A guide.\nmetadata:\n  layer: visual\n---\n\n# Title\n"
    untitled = "---\nname: library-selection\ndescription: A guide.\nmetadata:\n  layer: system\n---\n\nBody\n"

    with pytest.raises(SkillLibraryError, match=r"metadata.layer"):
        parse_system_skill(routed, folder_name="library-selection")
    with pytest.raises(SkillLibraryError, match=r"level-1 title"):
        parse_system_skill(untitled, folder_name="library-selection")


def test_an_oversized_system_skill_is_rejected() -> None:
    text = "---\nname: library-selection\ndescription: A guide.\nmetadata:\n  layer: system\n---\n\n# Title\n"
    text += "x" * MAX_SYSTEM_FILE_CHARACTERS

    with pytest.raises(SkillLibraryError, match="exceed the system limit"):
        parse_system_skill(text, folder_name="library-selection")
