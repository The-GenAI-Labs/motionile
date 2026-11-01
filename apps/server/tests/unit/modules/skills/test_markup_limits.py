import time

import pytest

from motionile.modules.skills import sanitize
from motionile.modules.skills.markup_limits import markup_budget_findings, scan_file
from motionile.modules.skills.sanitize import inspect_outcome
from motionile.modules.skills.user_domain import (
    MAX_MARKUP_ATTRIBUTES,
    MAX_MARKUP_BYTES,
    MAX_MARKUP_DEPTH,
    MAX_MARKUP_ELEMENTS,
    FileKind,
)
from motionile.modules.skills.validator import Finding, SkillFileData, ValidatedFile, ValidationOutcome, validate_skill

SKILL_MD = (
    b"---\nname: pacing-guide\ndescription: Pacing advice.\nmetadata:\n  motionile:\n    layer: visual\n---\nbody\n"
)
AT_CAP_SECONDS = 8.0


def inspect(*files: tuple[str, str]) -> ValidationOutcome:
    return inspect_outcome(validate_skill(SKILL_MD, [SkillFileData(path, text.encode()) for path, text in files]))


def timed(*files: tuple[str, str]) -> tuple[ValidationOutcome, float]:
    started = time.perf_counter()
    outcome = inspect(*files)
    return outcome, time.perf_counter() - started


@pytest.fixture
def parser_forbidden(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(path: str, text: str) -> list[Finding]:
        raise AssertionError(f"{path} reached the parser with {len(text)} characters")

    monkeypatch.setattr(sanitize, "TEXT_CHECKS", dict.fromkeys(sanitize.TEXT_CHECKS, refuse))


def codes(outcome: ValidationOutcome) -> list[str]:
    return [item.code for item in outcome.errors]


def validated(path: str, kind: FileKind, text: str) -> ValidatedFile:
    data = text.encode()
    return ValidatedFile(path, kind, data, b"\x00" * 32)


@pytest.mark.usefixtures("parser_forbidden")
def test_deeply_nested_markup_is_rejected_before_any_parse_in_linear_time() -> None:
    outcome = inspect(("deep.html", "<div>" * (MAX_MARKUP_BYTES // 5 - 1)))

    assert codes(outcome) == ["reference_too_deep"]


@pytest.mark.usefixtures("parser_forbidden")
def test_a_megabyte_of_nesting_is_refused_by_size_without_decoding_it() -> None:
    outcome = inspect(("huge.html", "<div>" * 200_000))

    assert codes(outcome) == ["reference_too_large"]


@pytest.mark.usefixtures("parser_forbidden")
def test_a_tag_with_thousands_of_attributes_is_rejected() -> None:
    attributes = " ".join(f"a{index}=1" for index in range(MAX_MARKUP_ATTRIBUTES + 1))

    outcome = inspect(("attrs.html", f"<div {attributes}>x</div>"))

    assert codes(outcome) == ["reference_too_many_attributes"]


def test_a_tag_at_the_attribute_limit_passes() -> None:
    attributes = " ".join(f"data-a{index}=1" for index in range(MAX_MARKUP_ATTRIBUTES))

    assert inspect(("attrs.html", f"<div {attributes}>x</div>")).ok


@pytest.mark.usefixtures("parser_forbidden")
def test_too_many_elements_in_one_file_are_rejected() -> None:
    outcome = inspect(("flat.html", "<p>x</p>" * (MAX_MARKUP_ELEMENTS + 1)))

    assert codes(outcome) == ["reference_too_many_elements"]


@pytest.mark.usefixtures("parser_forbidden")
def test_the_element_budget_is_shared_by_all_reference_files() -> None:
    half = "<p>x</p>" * (MAX_MARKUP_ELEMENTS // 2 + 1)

    outcome = inspect(("a.html", half), ("b.html", half), ("c.svg", "<svg xmlns='http://www.w3.org/2000/svg'/>"))

    assert codes(outcome) == ["reference_too_many_elements"]
    assert outcome.errors[0].path is None


def test_many_small_files_exceed_the_shared_element_budget() -> None:
    files = [validated(f"f{index}.html", FileKind.HTML, "<p>x</p>" * 400) for index in range(20)]

    findings = markup_budget_findings(files)

    assert [item.code for item in findings] == ["reference_too_many_elements"]


@pytest.mark.parametrize(
    "markup",
    [
        "<div a=b/>" * (MAX_MARKUP_DEPTH + 1),
        "<div/>" * (MAX_MARKUP_DEPTH + 1),
        "<svg><div/>" + "<div/>" * MAX_MARKUP_DEPTH,
        "<p>" * (MAX_MARKUP_DEPTH + 1),
        "<b><i>" * (MAX_MARKUP_DEPTH // 2 + 1),
        "<table><tr><td>" * (MAX_MARKUP_DEPTH // 3 + 1),
        "<DIV>" * (MAX_MARKUP_DEPTH + 1),
        "<div\n>" * (MAX_MARKUP_DEPTH + 1),
        "<div x='>' y=\">\">" * (MAX_MARKUP_DEPTH + 1),
    ],
)
def test_nesting_tricks_cannot_hide_depth_from_the_scan(markup: str) -> None:
    report = scan_file("tricks.html", markup, xml=False)

    assert report.problem is not None
    assert report.problem.code == "reference_too_deep"


def test_quoted_greater_than_signs_cannot_hide_attributes() -> None:
    attributes = " ".join(f'a{index}=">"' for index in range(MAX_MARKUP_ATTRIBUTES + 1))

    report = scan_file("quotes.html", f"<div {attributes}>", xml=False)

    assert report.problem is not None
    assert report.problem.code == "reference_too_many_attributes"


def test_self_closing_svg_children_do_not_count_as_nesting() -> None:
    markup = "<svg>" + "<path d='M0 0'/>" * (MAX_MARKUP_DEPTH * 4) + "</svg>"

    report = scan_file("icon.html", markup, xml=False)

    assert report.problem is None
    assert report.elements == MAX_MARKUP_DEPTH * 4 + 1


def test_closed_elements_free_their_depth() -> None:
    markup = "<div>x</div>" * (MAX_MARKUP_DEPTH * 10)

    assert scan_file("flat.html", markup, xml=False).problem is None


def test_comments_cdata_scripts_and_styles_are_skipped() -> None:
    markup = (
        "<!-- " + "<div>" * 500 + " -->"
        "<style>" + "<div>" * 500 + "</style>"
        "<svg><![CDATA[" + "<g>" * 500 + "]]></svg>"
        "<p>ok</p>"
    )

    report = scan_file("mixed.html", markup, xml=False)

    assert report.problem is None
    assert report.elements == 3


@pytest.mark.parametrize("unterminated", ["<!-- <div>", "<![CDATA[ <div>", "<script><div>", "<div x='", "<div "])
def test_unterminated_constructs_end_the_scan_in_linear_time(unterminated: str) -> None:
    started = time.perf_counter()
    report = scan_file("open.html", unterminated * 20_000, xml=False)

    assert report.problem is None or report.problem.code.startswith("reference_too")
    assert time.perf_counter() - started < AT_CAP_SECONDS


def test_xml_mode_treats_a_trailing_slash_as_self_closing() -> None:
    markup = "<svg xmlns='http://www.w3.org/2000/svg'>" + "<g/>" * 500 + "</svg>"

    assert scan_file("a.svg", markup, xml=True).problem is None


def test_an_svg_file_over_the_size_limit_is_rejected() -> None:
    padding = "<!--" + "x" * MAX_MARKUP_BYTES + "-->"

    outcome = inspect(("big.svg", f"<svg xmlns='http://www.w3.org/2000/svg'>{padding}</svg>"))

    assert codes(outcome) == ["reference_too_large"]


def test_a_file_just_under_every_limit_still_parses_in_bounded_time() -> None:
    outcome, seconds = timed(("flat.html", "<div>x</div>" * (MAX_MARKUP_ELEMENTS - 1)))

    assert outcome.ok
    assert seconds < AT_CAP_SECONDS


def test_wide_tags_at_the_attribute_limit_parse_in_bounded_time() -> None:
    row = "<i " + " ".join(f"a{index}=1" for index in range(MAX_MARKUP_ATTRIBUTES)) + ">x</i>"
    text = row * (MAX_MARKUP_BYTES // len(row))

    outcome, seconds = timed(("wide.html", text))

    assert outcome.ok
    assert seconds < AT_CAP_SECONDS
