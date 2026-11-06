from datetime import UTC, datetime

import pytest
from pydantic import TypeAdapter, ValidationError
from tests.unit.engine.ai.formats.support import product, spec

from motionile.engine.ai.formats import (
    DataTableFields,
    EventFields,
    FieldIssueCode,
    FormatFields,
    ProductFields,
    QuoteFields,
    cta_text_of,
    derived_numbers,
    fields_text,
    quotes_of,
    validate_format_fields,
)

ADAPTER: TypeAdapter[ProductFields | EventFields | DataTableFields | QuoteFields] = TypeAdapter(FormatFields)
EVENT = {
    "kind": "event",
    "title": "Bengaluru Product Meetup",
    "date": "2026-03-14",
    "startTime": "18:30",
    "timezone": "Asia/Kolkata",
    "place": "Koramangala Social, Bengaluru",
    "ctaText": "RSVP on our page",
}
TABLE = {
    "kind": "data_table",
    "columns": ["Year", "Rainfall (mm)"],
    "rows": [["2021", "820"], ["2022", "760"], ["2023", "690"]],
    "sourceNote": "District weather office annual report",
}
QUOTES = {
    "kind": "quotes",
    "quotes": [
        {"text": "The onboarding took us ten minutes.", "speaker": "Priya Nair", "role": "Head of Operations"},
        {"text": "Support answered before I finished my coffee.", "speaker": "Daniel Okafor"},
    ],
}


def codes(slug: str, value: object, *, now: datetime | None = None) -> list[FieldIssueCode]:
    fields = ADAPTER.validate_python(value) if value is not None else None
    return [issue.code for issue in validate_format_fields(spec(slug), fields, now=now)]


def test_the_union_picks_the_model_by_kind() -> None:
    assert isinstance(ADAPTER.validate_python(EVENT), EventFields)
    assert isinstance(ADAPTER.validate_python(TABLE), DataTableFields)
    assert isinstance(ADAPTER.validate_python(QUOTES), QuoteFields)
    assert isinstance(ADAPTER.validate_python({**product().model_dump(), "kind": "product"}), ProductFields)


@pytest.mark.parametrize(
    "value",
    [
        {"kind": "coupon"},
        {"kind": "product", "productName": "X", "ctaText": "Go", "price": "free"},
        {"kind": "product", "productName": "", "ctaText": "Go"},
        {"kind": "product", "productName": "X" * 81, "ctaText": "Go"},
        {"kind": "product", "productName": "X", "ctaText": "G" * 61},
        {"kind": "product", "productName": "X", "ctaText": "Go", "url": "http://example.com"},
        {"kind": "product", "productName": "X", "ctaText": "Go", "url": "https://example.com/" + "a" * 200},
        {"kind": "product", "productName": "X", "ctaText": "Go", "keyFeatures": ["f"] * 9},
        {"kind": "product", "productName": "X\u202eY", "ctaText": "Go"},
        {"kind": "product", "productName": "X\x07", "ctaText": "Go"},
        {**EVENT, "timezone": "Mars/Olympus"},
        {**EVENT, "startTime": "18:30+05:30"},
        {**EVENT, "place": "P" * 161},
        {**TABLE, "columns": ["Only"]},
        {**TABLE, "columns": ["A", "B", "C", "D", "E", "F", "G"]},
        {**TABLE, "columns": ["Year", "year"]},
        {**TABLE, "rows": [["2021"]]},
        {**TABLE, "rows": [["2021", "820"]] * 21},
        {**TABLE, "rows": [["2021", "8" * 41]]},
        {**TABLE, "sourceNote": ""},
        {"kind": "quotes", "quotes": []},
        {"kind": "quotes", "quotes": [{"text": "q" * 281, "speaker": "S"}]},
        {"kind": "quotes", "quotes": [{"text": "Fine.", "speaker": "S" * 81}]},
    ],
)
def test_bounds_and_shapes_are_enforced(value: object) -> None:
    with pytest.raises(ValidationError):
        ADAPTER.validate_python(value)


def test_text_is_stripped_and_nfc_normalized() -> None:
    fields = product(productName="  Cafe\u0301 Kit  ")

    assert fields.product_name == "Caf\u00e9 Kit"


@pytest.mark.parametrize(
    ("slug", "value", "expected"),
    [
        ("educational-explainer", None, []),
        ("educational-explainer", TABLE, [FieldIssueCode.FIELDS_NOT_ALLOWED]),
        ("promo-ad", None, [FieldIssueCode.FIELDS_REQUIRED]),
        ("promo-ad", EVENT, [FieldIssueCode.FIELDS_KIND_MISMATCH]),
        ("event-invite", EVENT, []),
        ("data-story", TABLE, []),
        ("quote-card", QUOTES, []),
        ("quote-card", TABLE, [FieldIssueCode.FIELDS_KIND_MISMATCH]),
        ("tutorial-how-to", QUOTES, [FieldIssueCode.FIELDS_NOT_ALLOWED]),
    ],
)
def test_fields_are_validated_against_the_format(slug: str, value: object, expected: list[FieldIssueCode]) -> None:
    assert codes(slug, value) == expected


def test_product_fields_fit_every_product_format() -> None:
    for slug in ("product-demo", "feature-highlight", "promo-ad", "announcement-launch", "changelog-recap"):
        assert validate_format_fields(spec(slug), product()) == []


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (datetime(2026, 3, 13, 18, 0, tzinfo=UTC), []),
        (datetime(2026, 3, 13, 20, 0, tzinfo=UTC), []),
        (datetime(2026, 3, 14, 12, 59, tzinfo=UTC), []),
        (datetime(2026, 3, 14, 13, 1, tzinfo=UTC), [FieldIssueCode.EVENT_IN_PAST]),
        (datetime(2026, 3, 14, 19, 0, tzinfo=UTC), [FieldIssueCode.EVENT_IN_PAST]),
    ],
)
def test_an_event_in_the_past_is_refused_in_its_own_time_zone(now: datetime, expected: list[FieldIssueCode]) -> None:
    assert codes("event-invite", EVENT, now=now) == expected


def test_an_event_without_a_start_time_is_past_only_after_its_day() -> None:
    undated = {key: value for key, value in EVENT.items() if key != "startTime"}

    assert codes("event-invite", undated, now=datetime(2026, 3, 14, 18, 0, tzinfo=UTC)) == []
    assert codes("event-invite", undated, now=datetime(2026, 3, 14, 18, 31, tzinfo=UTC)) == [
        FieldIssueCode.EVENT_IN_PAST
    ]


def test_the_cta_and_quotes_are_read_from_the_fields() -> None:
    assert cta_text_of(product()) == "Shop the kit"
    assert cta_text_of(ADAPTER.validate_python(EVENT)) == "RSVP on our page"
    assert cta_text_of(ADAPTER.validate_python(TABLE)) is None
    assert cta_text_of(None) is None
    assert [quote.speaker for quote in quotes_of(ADAPTER.validate_python(QUOTES))] == ["Priya Nair", "Daniel Okafor"]
    assert quotes_of(product()) == ()


def test_fields_render_as_deterministic_plain_text() -> None:
    assert fields_text(product()) == (
        "Product name: Brewly Cold Brew Kit\n"
        "Key features:\n"
        "- Brews overnight in the fridge\n"
        "- Reusable steel filter\n"
        "Offer: 20% off your first kit with code FIRST20\n"
        "Call to action: Shop the kit"
    )
    assert fields_text(ADAPTER.validate_python(EVENT)) == (
        "Event: Bengaluru Product Meetup\n"
        "Date: 2026-03-14\n"
        "Start time: 18:30 (6:30 PM, Asia/Kolkata)\n"
        "Place: Koramangala Social, Bengaluru\n"
        "Call to action: RSVP on our page"
    )
    assert fields_text(ADAPTER.validate_python(TABLE)) == (
        "Year | Rainfall (mm)\n2021 | 820\n2022 | 760\n2023 | 690\nSource: District weather office annual report"
    )
    assert fields_text(ADAPTER.validate_python(QUOTES)) == (
        "Quote 1: The onboarding took us ten minutes.\n"
        "Speaker 1: Priya Nair, Head of Operations\n"
        "Quote 2: Support answered before I finished my coffee.\n"
        "Speaker 2: Daniel Okafor"
    )


def test_derived_numbers_cover_differences_sums_and_percentage_changes_within_a_column() -> None:
    numbers = derived_numbers(ADAPTER.validate_python(TABLE))

    assert {"130", "60", "70", "2270", "15.9", "16", "9", "7.3", "18.8"} <= numbers
    assert derived_numbers(product()) == frozenset()
    assert derived_numbers(None) == frozenset()
