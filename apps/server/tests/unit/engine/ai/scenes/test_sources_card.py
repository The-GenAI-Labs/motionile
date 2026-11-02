import json
import re
from pathlib import Path

import pytest
from tests.scene_support import make_storyboard

from motionile.engine.ai.scenes.composer import compose
from motionile.engine.ai.scenes.sources_card import (
    MAX_CARD_ENTRIES,
    MAX_TITLE_CHARACTERS,
    CardSource,
    card_duration_ms,
    card_entries,
    card_text,
    sources_card_module,
)
from motionile.engine.ai.scenes.static_checks import check_scene_module
from motionile.engine.ai.scenes.style_tokens import DEFAULT_STYLE_TOKENS
from motionile.engine.ai.storyboard import SOURCES_SCENE_ID, StoryboardLimits
from motionile.engine.render.sanitize import sanitize_composition

GOLDEN = Path(__file__).resolve().parents[4] / "fixtures" / "ai" / "sources-card"
TWO_SOURCES = [
    CardSource("Ocean tides explained", "https://www.noaa.example/tides/overview"),
    CardSource("Field notes", None),
]
ENTRIES_LITERAL = re.compile(r"^const ENTRIES = (.*);$", re.MULTILINE)


def entries_of(builder: str) -> list[dict[str, str]]:
    match = ENTRIES_LITERAL.search(builder)
    assert match is not None
    entries: list[dict[str, str]] = json.loads(match.group(1))
    return entries


def test_the_card_matches_the_golden_files_byte_for_byte() -> None:
    module = sources_card_module("en", TWO_SOURCES)

    assert module.builder.encode("utf-8") == (GOLDEN / "two-sources.js").read_bytes()
    assert module.css.encode("utf-8") == (GOLDEN / "two-sources.css").read_bytes()


def test_the_card_is_deterministic_and_independent_of_object_identity() -> None:
    assert sources_card_module("en", TWO_SOURCES) == sources_card_module("en", list(TWO_SOURCES))
    assert sources_card_module("en", TWO_SOURCES) != sources_card_module("hi", TWO_SOURCES)


def test_the_card_passes_the_static_checks() -> None:
    assert check_scene_module(sources_card_module("en", TWO_SOURCES)) == []
    assert check_scene_module(sources_card_module("hi", [])) == []


def test_the_card_css_is_scoped_to_the_sources_scene_and_uses_only_tokens() -> None:
    css = sources_card_module("en", TWO_SOURCES).css

    assert "__ROOT__" not in css
    assert set(re.findall(r"^(\.[^\s{,]+)", css, flags=re.MULTILINE)) == {".mo-s-sources"}
    assert re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", css) is None


def test_hosts_come_from_the_address_without_www() -> None:
    entries, hidden = card_entries(TWO_SOURCES)

    assert [(entry.title, entry.host) for entry in entries] == [
        ("Ocean tides explained", "noaa.example"),
        ("Field notes", ""),
    ]
    assert hidden == 0


def test_duplicates_collapse_and_extra_sources_are_counted() -> None:
    sources = [CardSource(f"Source {index}", f"https://site{index}.example/a") for index in range(MAX_CARD_ENTRIES + 3)]
    sources.insert(1, sources[0])

    entries, hidden = card_entries(sources)

    assert [entry.title for entry in entries] == [f"Source {index}" for index in range(MAX_CARD_ENTRIES)]
    assert hidden == 3
    assert '"+3"' in sources_card_module("en", sources).builder


def test_long_titles_and_control_characters_are_cleaned() -> None:
    entries, _ = card_entries([CardSource("A" * 200 + "\u0007\n\tB", "https://example.com/x")])

    assert len(entries[0].title) == MAX_TITLE_CHARACTERS
    assert entries[0].title.endswith("\N{HORIZONTAL ELLIPSIS}")
    (clean,) = card_entries([CardSource("Line one\n\nline\ttwo\u0007", None)])[0]
    assert clean.title == "Line one line two"


def test_a_source_without_a_title_falls_back_to_its_host_and_nothing_else_is_shown() -> None:
    entries, _ = card_entries([CardSource("  ", "https://docs.example.org/a"), CardSource("", None)])

    assert [(entry.title, entry.host) for entry in entries] == [("docs.example.org", "docs.example.org")]


HOSTILE_TITLES = [
    "</script><script>alert(1)</script>",
    "<!-- comment -->",
    '"; globalThis.leak = 1; "',
    "${process.env.SECRET}",
    "\\u003c/style>",
    "a & b < c > d",
    "\u2028\u2029 line separators",
]


@pytest.mark.parametrize("title", HOSTILE_TITLES)
def test_hostile_titles_are_data_and_never_code(title: str) -> None:
    module = sources_card_module("en", [CardSource(title, "https://example.com/p")])

    assert check_scene_module(module) == []
    for fragment in ("<", ">", "&", "\u2028", "\u2029"):
        assert fragment not in module.builder.split("\n", 1)[0]
    (entry,) = entries_of(module.builder)
    assert entry["host"] == "example.com"
    assert "textContent" in module.builder
    assert "innerHTML" not in module.builder


def test_the_card_composes_and_passes_the_sanitizer_in_every_aspect_set() -> None:
    storyboard = make_storyboard(["hook", SOURCES_SCENE_ID])
    hook = sources_card_module("en", []).model_copy(update={"scene_id": "hook", "css": ""})
    card = sources_card_module("en", TWO_SOURCES)

    html = compose([hook, card], storyboard, DEFAULT_STYLE_TOKENS)
    result = sanitize_composition(html, scene_ids=["hook", SOURCES_SCENE_ID])

    assert result.findings == ()
    assert html == compose([card, hook], storyboard, DEFAULT_STYLE_TOKENS)


def test_the_narration_is_short_fixed_and_localized() -> None:
    assert card_text("en").narration == "These are the sources used in this video."
    assert card_text("en-IN") == card_text("en")
    assert card_text("hi-IN").heading == "स्रोत"
    assert card_text("fr") == card_text("en")


@pytest.mark.parametrize("language", ["en", "hi-IN", "ja"])
def test_the_card_duration_follows_the_speaking_rate_and_stays_short(language: str) -> None:
    limits = StoryboardLimits()
    duration = card_duration_ms(language, limits)
    words = len(card_text(language).narration.split())

    assert limits.min_words_per_second <= words / (duration / 1000) <= limits.max_words_per_second
    assert 1_000 <= duration <= 5_000
