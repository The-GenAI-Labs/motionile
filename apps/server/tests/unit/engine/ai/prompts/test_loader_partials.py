import hashlib
from pathlib import Path

import pytest

from motionile.engine.ai.prompts import PromptSourceError, load_prompt_sources
from motionile.engine.ai.prompts.loader import (
    SECURITY_PREAMBLE,
    PromptPartial,
    expand_draft_partials,
    load_partials,
    missing_partials,
    parse_partial_source,
    parse_prompt_source,
    shipped_partials,
)

PARTIAL = "---\nname: rules\nversion: 2\nvariables:\n  - canary\n---\n# Rules\n\nMarker {{ canary }}.\n"
PROMPT = (
    "---\nkey: guard.input\nversion: 1\nvariables:\n  - canary\npartials:\n  - rules@2\n---\n"
    "# Identity\n\n@partial rules@2\n\n# Task\n"
)


def partials() -> dict[str, PromptPartial]:
    partial = parse_partial_source(PARTIAL, origin="rules.md")
    return {partial.reference: partial}


def test_a_partial_is_expanded_in_place_and_covered_by_the_checksum() -> None:
    source = parse_prompt_source(PROMPT, origin="guard.input.md", partials=partials())

    assert source.body == "# Identity\n\n# Rules\n\nMarker {{ canary }}.\n\n# Task\n"
    assert source.partials == ("rules@2",)
    assert source.checksum == hashlib.sha256(source.body.encode("utf-8")).digest()


def test_the_partial_supplies_the_canary_variable() -> None:
    assert parse_prompt_source(PROMPT, origin="a", partials=partials()).variables == ("canary",)


@pytest.mark.parametrize(
    ("prompt", "message"),
    [
        (PROMPT.replace("@partial rules@2\n", ""), "exactly once"),
        (PROMPT.replace("@partial rules@2", "@partial rules@2\n@partial rules@2"), "exactly once"),
        (PROMPT.replace("@partial rules@2", "@partial other@1"), "exactly once"),
        (PROMPT.replace("rules@2", "rules@3"), "unknown partials"),
        (PROMPT.replace("  - rules@2\n", "  - rules@2\n  - rules@2\n"), "unique"),
        (PROMPT.replace("  - rules@2\n", "  - Rules\n"), "frontmatter is invalid"),
    ],
)
def test_inconsistent_partials_are_rejected(prompt: str, message: str) -> None:
    with pytest.raises(PromptSourceError, match=message):
        parse_prompt_source(prompt, origin="guard.input.md", partials=partials())


@pytest.mark.parametrize(
    ("partial", "message"),
    [
        (PARTIAL.replace("Marker {{ canary }}.", "Marker."), "exactly the variables"),
        (PARTIAL.replace("Marker {{ canary }}.", "@partial other@1"), "another partial"),
        (PARTIAL.replace("name: rules", "name: Rules"), "frontmatter is invalid"),
        (PARTIAL.replace("version: 2", "version: 0"), "frontmatter is invalid"),
        ("no frontmatter", "frontmatter block"),
    ],
)
def test_invalid_partials_are_rejected(partial: str, message: str) -> None:
    with pytest.raises(PromptSourceError, match=message):
        parse_partial_source(partial, origin="rules.md")


def test_partial_files_must_be_named_after_the_partial(tmp_path: Path) -> None:
    (tmp_path / "other.md").write_text(PARTIAL, encoding="utf-8")

    with pytest.raises(PromptSourceError, match="file name"):
        load_partials(tmp_path)


def test_a_missing_partials_directory_has_no_partials(tmp_path: Path) -> None:
    assert load_partials(tmp_path / "absent") == {}


def test_prompts_load_their_partials_from_the_directory_beside_them(tmp_path: Path) -> None:
    (tmp_path / "partials").mkdir()
    (tmp_path / "partials" / "rules.md").write_text(PARTIAL, encoding="utf-8")
    (tmp_path / "guard.input.md").write_text(PROMPT, encoding="utf-8")

    (source,) = load_prompt_sources(tmp_path)

    assert "# Rules" in source.body


def test_a_draft_may_include_the_shipped_preamble_by_reference() -> None:
    body = expand_draft_partials(f"# Identity and mission\n\n@partial {SECURITY_PREAMBLE}\n\n# Task and output\n")

    assert shipped_partials()[SECURITY_PREAMBLE].text in body
    assert "@partial" not in body


@pytest.mark.parametrize(
    "body",
    ["@partial missing@1\n", f"@partial {SECURITY_PREAMBLE}\n@partial {SECURITY_PREAMBLE}\n"],
)
def test_a_draft_cannot_include_unknown_or_repeated_partials(body: str) -> None:
    with pytest.raises(PromptSourceError):
        expand_draft_partials(body)


def test_a_draft_without_the_preamble_misses_it() -> None:
    preamble = shipped_partials()[SECURITY_PREAMBLE].text

    assert missing_partials("planner.storyboard", "# Role\n\nPlan videos. {{ canary }}\n") == (SECURITY_PREAMBLE,)
    assert missing_partials("planner.storyboard", f"# Role\n\n{preamble}\n") == ()
    assert missing_partials("unknown.key", "anything") == ()
