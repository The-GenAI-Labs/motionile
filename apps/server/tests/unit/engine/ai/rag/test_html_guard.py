import contextlib
import time

import pytest
from tests.unit.engine.ai.rag.documents import LONG_PARAGRAPH, html_page, limits

from motionile.engine.ai.rag import extract_document
from motionile.engine.ai.rag.errors import ContentTooLarge
from motionile.engine.ai.rag.extract_html import extract_html
from motionile.engine.ai.rag.html_guard import HTML_LIMITS, MAX_HTML_BYTES, guard_html

REJECTION_SECONDS = 0.5
AT_CAP_SECONDS = 15.0


def limit_of(markup: str) -> str:
    with pytest.raises(ContentTooLarge) as raised:
        guard_html(markup)
    return raised.value.limit


def test_deep_nesting_that_took_forty_seconds_to_parse_is_refused_in_milliseconds() -> None:
    markup = "<div>" * 20_000 + "text words enough text to count here and more words"

    started = time.perf_counter()
    limit = limit_of(markup)

    assert limit == "depth"
    assert len(markup) > 100_000
    assert time.perf_counter() - started < REJECTION_SECONDS


@pytest.mark.parametrize("size", [5_000, 10_000, 20_000])
def test_extraction_of_nested_pages_never_reaches_the_parser(size: int) -> None:
    markup = html_page("<div>" * size + "<p>" + LONG_PARAGRAPH + "</p>").decode()

    started = time.perf_counter()
    with pytest.raises(ContentTooLarge) as raised:
        extract_html(markup, limits())

    assert raised.value.limit == "depth"
    assert time.perf_counter() - started < REJECTION_SECONDS


def test_the_depth_limit_is_inclusive() -> None:
    allowed = "<div>" * HTML_LIMITS.max_depth + "</div>" * HTML_LIMITS.max_depth
    refused = "<div>" * (HTML_LIMITS.max_depth + 1)

    guard_html(allowed)
    assert limit_of(refused) == "depth"


def test_pages_over_one_mebibyte_are_refused_before_scanning() -> None:
    started = time.perf_counter()
    limit = limit_of("a" * (MAX_HTML_BYTES + 1))

    assert limit == "bytes"
    assert time.perf_counter() - started < REJECTION_SECONDS


def test_too_many_elements_are_refused_quickly() -> None:
    markup = "<p>x</p>" * (HTML_LIMITS.max_elements + 1)

    started = time.perf_counter()
    limit = limit_of(markup)

    assert limit == "elements"
    assert time.perf_counter() - started < REJECTION_SECONDS


def test_a_flood_of_stray_closing_tags_is_refused() -> None:
    markup = "<p>x</p>" + "</i>" * (HTML_LIMITS.max_tags + 1)

    started = time.perf_counter()
    limit = limit_of(markup)

    assert limit == "elements"
    assert time.perf_counter() - started < REJECTION_SECONDS


def test_a_tag_with_too_many_attributes_is_refused() -> None:
    attributes = " ".join(f"a{index}=1" for index in range(HTML_LIMITS.max_attributes + 1))

    assert limit_of(f"<div {attributes}>text</div>") == "attributes"


def test_unterminated_constructs_cannot_make_the_scan_quadratic() -> None:
    started = time.perf_counter()
    for fragment in ("<!-- <div>", "<div x='", "<script><div>", "<div " + "a=1 " * 50):
        try:
            guard_html(fragment * 20_000)
        except ContentTooLarge:
            continue

    assert time.perf_counter() - started < 2.0


def test_the_caps_still_admit_a_large_realistic_page_and_extract_it_in_bounded_time() -> None:
    paragraphs = "".join(f"<p>{LONG_PARAGRAPH[:60]} number {index}.</p>" for index in range(9_000))
    markup = html_page(f"<main><h1>Big page</h1>{paragraphs}</main>", title="Big page").decode()
    assert len(markup) < MAX_HTML_BYTES

    started = time.perf_counter()
    document = extract_html(markup, limits(max_characters=400_000, truncate=True))

    assert document.title == "Big page"
    assert document.blocks
    assert time.perf_counter() - started < AT_CAP_SECONDS


def test_the_worst_admitted_shapes_parse_in_bounded_time() -> None:
    shapes = {
        "deep and repeated": ("<div>" * 199 + f"<p>{LONG_PARAGRAPH}</p>" + "</div>" * 199) * 50,
        "formatting restarts": "<p><b>" + f"{LONG_PARAGRAPH}<p><b>" * 3_000,
        "nested lists": ("<ul><li>" * 190 + LONG_PARAGRAPH + "</li></ul>" * 190) * 30,
    }
    for name, body in shapes.items():
        markup = html_page(body).decode()

        started = time.perf_counter()
        with contextlib.suppress(ContentTooLarge):
            extract_html(markup, limits(max_characters=400_000, truncate=True))

        assert time.perf_counter() - started < AT_CAP_SECONDS, name


def test_a_document_reaches_the_guard_through_the_public_entry_point() -> None:
    markup = html_page("<div>" * 3_000 + LONG_PARAGRAPH)

    with pytest.raises(ContentTooLarge) as raised:
        extract_document(markup, limits=limits())

    assert raised.value.limit == "depth"
