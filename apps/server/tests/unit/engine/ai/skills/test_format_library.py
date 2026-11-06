import math
import re
from collections.abc import Mapping
from typing import cast

import pytest
from tests.unit.engine.ai.skills.support import documents_in, library, skill_text

from motionile.engine.ai.formats import FORMAT_SLUGS, FormatSpec
from motionile.engine.ai.job_options import DEFAULT_VIDEO_TYPE
from motionile.engine.ai.ports import SkillLayer
from motionile.engine.ai.skills.loader import (
    SHIPPED_SKILLS,
    SkillLibraryError,
    format_specs,
    parse_skill_document,
    shipped_format_specs,
)
from motionile.engine.ai.storyboard import StoryboardLimits

PRESETS_LINE = re.compile(r"^Presets: (?P<values>.+) seconds\.", re.MULTILINE)
HOOK_LINE = re.compile(r"within (?P<seconds>\d) seconds: (?P<words>\w+) words or fewer")
NUMBER_WORDS = {"five": 5, "eight": 8}
REQUIRED_SECTIONS = (
    "## When to use",
    "## Structure",
    "## Pacing",
    "## Hook",
    "## Call to action",
    "## Durations and aspects",
    "## Honesty",
    "## Media",
    "## Worked example",
    "## Don't",
)
EXPECTED = {
    "educational-explainer": ((10, 30, 60, 90, 120), ("16:9",), "none", False, None, False, False, 4),
    "product-demo": ((30, 45, 60, 90), ("16:9", "9:16"), "product", True, 3000, True, False, 6),
    "feature-highlight": ((15, 20, 30, 45), ("9:16", "1:1"), "product", True, 2000, True, False, 3),
    "promo-ad": ((15, 20, 30), ("9:16", "1:1"), "product", True, 2000, True, False, 4),
    "announcement-launch": ((20, 30, 45, 60), ("16:9", "9:16"), "product", True, 3000, True, False, 4),
    "tutorial-how-to": ((30, 45, 60, 90, 120), ("16:9",), "none", False, None, False, True, 4),
    "tips-listicle": ((20, 30, 45, 60), ("9:16",), "none", False, 3000, False, True, 4),
    "data-story": ((30, 45, 60, 90), ("16:9",), "data_table", False, 3000, False, False, 2),
    "changelog-recap": ((20, 30, 45, 60, 90), ("16:9",), "product", True, 3000, True, False, 2),
    "event-invite": ((10, 15, 20, 30), ("9:16", "1:1"), "event", True, 2000, True, False, 3),
    "quote-card": ((10, 15, 20, 30), ("1:1", "9:16"), "quotes", True, None, False, False, 2),
}


def spec_facts(spec: FormatSpec) -> tuple[object, ...]:
    return (
        spec.duration_presets_s,
        spec.default_aspects,
        spec.fields_kind,
        spec.promotional,
        spec.hook_window_ms,
        spec.single_cta,
        spec.numbered_steps,
        spec.max_media_requests,
    )


def format_problems(text: str, folder: str = "promo-ad") -> str:
    with pytest.raises(SkillLibraryError) as raised:
        parse_skill_document(text, folder_layer=SkillLayer.FORMAT, folder_name=folder)
    return str(raised.value)


def test_the_eleven_formats_ship_in_the_documented_order() -> None:
    assert SHIPPED_SKILLS[SkillLayer.FORMAT] == FORMAT_SLUGS
    assert len(FORMAT_SLUGS) == 11
    assert FORMAT_SLUGS[0] == DEFAULT_VIDEO_TYPE
    assert {document.slug for document in documents_in(SkillLayer.FORMAT)} == set(FORMAT_SLUGS)


def test_every_format_skill_declares_the_documented_spec() -> None:
    specs = shipped_format_specs()

    assert set(specs) == set(EXPECTED)
    for slug, expected in EXPECTED.items():
        assert spec_facts(specs[slug]) == expected, slug
        assert specs[slug].example_thumbnail == f"/images/formats/{slug}.webp"


def test_only_format_documents_carry_a_spec_and_the_spec_repeats_their_metadata() -> None:
    for document in library():
        metadata = cast("Mapping[str, object]", document.frontmatter["metadata"])
        if document.layer is not SkillLayer.FORMAT:
            assert document.format_spec is None
            assert "format" not in metadata
            continue
        assert "format" in metadata
        spec = document.format_spec
        assert spec is not None
        assert (spec.slug, spec.title, spec.description) == (document.slug, document.name, document.description)
    assert format_specs(library()) == dict(shipped_format_specs())


def test_promotional_and_data_bound_formats_enforce_claims() -> None:
    enforced = {slug for slug, spec in shipped_format_specs().items() if spec.claims_enforced}

    assert enforced == {
        "product-demo",
        "feature-highlight",
        "promo-ad",
        "announcement-launch",
        "data-story",
        "changelog-recap",
        "event-invite",
        "quote-card",
    }


@pytest.mark.parametrize("slug", FORMAT_SLUGS)
def test_every_format_body_has_the_required_sections(slug: str) -> None:
    body = next(document.body for document in documents_in(SkillLayer.FORMAT) if document.slug == slug)

    positions = [body.find(section) for section in REQUIRED_SECTIONS]
    assert all(position >= 0 for position in positions), slug
    assert positions == sorted(positions), slug


@pytest.mark.parametrize("slug", FORMAT_SLUGS)
def test_the_presets_in_the_body_match_the_frontmatter(slug: str) -> None:
    body = next(document.body for document in documents_in(SkillLayer.FORMAT) if document.slug == slug)
    match = PRESETS_LINE.search(body)

    assert match is not None, slug
    assert tuple(int(value) for value in re.findall(r"\d+", match["values"])) == (
        shipped_format_specs()[slug].duration_presets_s
    )


@pytest.mark.parametrize("slug", [slug for slug in FORMAT_SLUGS if EXPECTED[slug][4] is not None])
def test_the_hook_rule_in_the_body_fits_the_deterministic_hook_check(slug: str) -> None:
    spec = shipped_format_specs()[slug]
    body = next(document.body for document in documents_in(SkillLayer.FORMAT) if document.slug == slug)
    match = HOOK_LINE.search(body)

    assert match is not None, slug
    assert spec.hook_window_ms is not None
    assert int(match["seconds"]) * 1000 == spec.hook_window_ms
    words = NUMBER_WORDS[match["words"]]
    rate = StoryboardLimits().max_words_per_second
    assert round(words / rate * 1000) <= spec.hook_window_ms
    assert round((words + 1) / rate * 1000) > spec.hook_window_ms
    assert words == math.floor(spec.hook_window_ms / 1000 * rate)


@pytest.mark.parametrize("slug", [slug for slug in FORMAT_SLUGS if EXPECTED[slug][5]])
def test_single_call_to_action_formats_ask_for_the_given_text_word_for_word(slug: str) -> None:
    body = next(document.body for document in documents_in(SkillLayer.FORMAT) if document.slug == slug)

    assert "word for word" in body
    assert "final scene" in body


@pytest.mark.parametrize("slug", [slug for slug in FORMAT_SLUGS if EXPECTED[slug][6]])
def test_numbered_formats_describe_the_numbering_the_check_reads(slug: str) -> None:
    body = next(document.body for document in documents_in(SkillLayer.FORMAT) if document.slug == slug)

    assert '"1. ' in body
    assert "first on-screen text item" in body


def test_a_format_skill_without_format_metadata_is_rejected() -> None:
    text = skill_text(SkillLayer.FORMAT, "promo-ad")
    start = text.index("  format:\n")
    end = text.index("---", start)

    assert "a format skill needs metadata.format" in format_problems(text[:start] + text[end:])


def test_format_metadata_is_rejected_outside_the_format_layer() -> None:
    text = skill_text(SkillLayer.VISUAL, "flow-diagram").replace(
        "layer: visual",
        "layer: visual\n  format:\n    duration_presets: [30]\n    default_aspects: ['16:9']\n"
        "    fields_kind: none\n    promotional: false\n    max_media_requests: 1",
        1,
    )

    with pytest.raises(SkillLibraryError) as raised:
        parse_skill_document(text, folder_layer=SkillLayer.VISUAL, folder_name="flow-diagram")

    assert "only format skills carry metadata.format" in str(raised.value)


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ('default_aspects: ["9:16", "1:1"]', "default_aspects: [9:16]", "metadata.format.default_aspects"),
        ("duration_presets: [15, 20, 30]", "duration_presets: [30, 20]", "strictly increasing"),
        ("duration_presets: [15, 20, 30]", "duration_presets: [5, 20]", "metadata.format.duration_presets"),
        ("fields_kind: product", "fields_kind: coupon", "metadata.format.fields_kind"),
        ("hook_window_ms: 2000", "hook_window_ms: 100", "metadata.format.hook_window_ms"),
        ("max_media_requests: 4", "max_media_requests: 99", "metadata.format.max_media_requests"),
        ("single_cta: true", "single_cta: true\n    tone: loud", "metadata.format.tone"),
    ],
)
def test_invalid_format_metadata_is_rejected(old: str, new: str, expected: str) -> None:
    text = skill_text(SkillLayer.FORMAT, "promo-ad")
    assert old in text

    assert expected in format_problems(text.replace(old, new, 1))


def test_a_format_skill_over_the_size_budget_is_rejected() -> None:
    text = skill_text(SkillLayer.FORMAT, "promo-ad")

    assert "exceed the format limit of 6000" in format_problems(text + "filler\n" * 400)
