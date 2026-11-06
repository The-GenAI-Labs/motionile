import datetime as dt
import unicodedata
from enum import StrEnum
from typing import Annotated, Final, Literal, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AfterValidator, Field, StringConstraints, field_validator, model_validator

from motionile.engine.ai.base import AiModel
from motionile.engine.ai.claims import NUMBER, normalise_number
from motionile.engine.ai.formats.spec import FieldsKind, FormatSpec

MAX_PRODUCT_NAME_CHARS: Final = 80
MAX_URL_CHARS: Final = 200
MAX_KEY_FEATURES: Final = 8
MAX_FEATURE_CHARS: Final = 120
MAX_OFFER_CHARS: Final = 160
MAX_CTA_CHARS: Final = 60
MAX_EVENT_TITLE_CHARS: Final = 120
MAX_TIMEZONE_CHARS: Final = 64
MAX_PLACE_CHARS: Final = 160
MIN_COLUMNS: Final = 2
MAX_COLUMNS: Final = 6
MAX_COLUMN_CHARS: Final = 40
MAX_ROWS: Final = 20
MAX_CELL_CHARS: Final = 40
MAX_SOURCE_NOTE_CHARS: Final = 200
MAX_QUOTES: Final = 6
MAX_QUOTE_CHARS: Final = 280
MAX_SPEAKER_CHARS: Final = 80
MAX_ROLE_CHARS: Final = 80
HALF_DAY_HOURS: Final = 12
PERCENT: Final = 100
BIDI_CONTROLS: Final = frozenset(chr(code) for code in (*range(0x202A, 0x202F), *range(0x2066, 0x206A)))
REFUSED_CATEGORIES: Final = frozenset({"Cc", "Cs", "Co", "Cn"})


def plain_line(value: str) -> str:
    for character in value:
        if character in BIDI_CONTROLS or unicodedata.category(character) in REFUSED_CATEGORIES:
            raise ValueError("the text contains control or formatting characters")
    return unicodedata.normalize("NFC", value)


def known_timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise ValueError("unknown time zone") from None
    return value


def bounded_text(maximum: int) -> StringConstraints:
    return StringConstraints(strip_whitespace=True, min_length=1, max_length=maximum)


type ProductName = Annotated[str, bounded_text(MAX_PRODUCT_NAME_CHARS), AfterValidator(plain_line)]
type ProductUrl = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=MAX_URL_CHARS, pattern=r"^https://[^\s<>\"'`]+$"),
]
type FeatureText = Annotated[str, bounded_text(MAX_FEATURE_CHARS), AfterValidator(plain_line)]
type OfferText = Annotated[str, bounded_text(MAX_OFFER_CHARS), AfterValidator(plain_line)]
type CtaText = Annotated[str, bounded_text(MAX_CTA_CHARS), AfterValidator(plain_line)]
type EventTitle = Annotated[str, bounded_text(MAX_EVENT_TITLE_CHARS), AfterValidator(plain_line)]
type TimeZoneName = Annotated[str, bounded_text(MAX_TIMEZONE_CHARS), AfterValidator(known_timezone)]
type PlaceText = Annotated[str, bounded_text(MAX_PLACE_CHARS), AfterValidator(plain_line)]
type ColumnName = Annotated[str, bounded_text(MAX_COLUMN_CHARS), AfterValidator(plain_line)]
type CellText = Annotated[str, bounded_text(MAX_CELL_CHARS), AfterValidator(plain_line)]
type SourceNote = Annotated[str, bounded_text(MAX_SOURCE_NOTE_CHARS), AfterValidator(plain_line)]
type QuoteText = Annotated[str, bounded_text(MAX_QUOTE_CHARS), AfterValidator(plain_line)]
type SpeakerName = Annotated[str, bounded_text(MAX_SPEAKER_CHARS), AfterValidator(plain_line)]
type SpeakerRole = Annotated[str, bounded_text(MAX_ROLE_CHARS), AfterValidator(plain_line)]


class ProductFields(AiModel):
    kind: Literal["product"]
    product_name: ProductName
    url: ProductUrl | None = None
    key_features: Annotated[list[FeatureText], Field(max_length=MAX_KEY_FEATURES)] = Field(default_factory=list[str])
    offer: OfferText | None = None
    cta_text: CtaText


class EventFields(AiModel):
    kind: Literal["event"]
    title: EventTitle
    date: dt.date
    start_time: dt.time | None = None
    timezone: TimeZoneName
    place: PlaceText
    cta_text: CtaText | None = None

    @field_validator("start_time")
    @classmethod
    def start_time_is_local(cls, value: dt.time | None) -> dt.time | None:
        if value is not None and value.tzinfo is not None:
            raise ValueError("the start time is a local time without an offset; the time zone is a separate field")
        return value

    def starts_before(self, moment: dt.datetime) -> bool:
        local = moment.astimezone(ZoneInfo(self.timezone))
        if self.date != local.date():
            return self.date < local.date()
        return self.start_time is not None and self.start_time < local.time()


class DataTableFields(AiModel):
    kind: Literal["data_table"]
    columns: Annotated[list[ColumnName], Field(min_length=MIN_COLUMNS, max_length=MAX_COLUMNS)]
    rows: Annotated[list[list[CellText]], Field(min_length=1, max_length=MAX_ROWS)]
    source_note: SourceNote

    @model_validator(mode="after")
    def rows_match_the_columns(self) -> Self:
        if len({column.casefold() for column in self.columns}) != len(self.columns):
            raise ValueError("column names must be unique")
        width = len(self.columns)
        for index, row in enumerate(self.rows):
            if len(row) != width:
                raise ValueError(f"row {index + 1} has {len(row)} cells; the table has {width} columns")
        return self


class Quote(AiModel):
    text: QuoteText
    speaker: SpeakerName
    role: SpeakerRole | None = None


class QuoteFields(AiModel):
    kind: Literal["quotes"]
    quotes: Annotated[list[Quote], Field(min_length=1, max_length=MAX_QUOTES)]


type FormatFieldsValue = ProductFields | EventFields | DataTableFields | QuoteFields
type FormatFields = Annotated[FormatFieldsValue, Field(discriminator="kind")]


class FieldIssueCode(StrEnum):
    FIELDS_REQUIRED = "format_fields_required"
    FIELDS_NOT_ALLOWED = "format_fields_not_allowed"
    FIELDS_KIND_MISMATCH = "format_fields_kind_mismatch"
    EVENT_IN_PAST = "event_in_past"


class FieldIssue(AiModel):
    code: FieldIssueCode
    path: str | None = None
    message: str


def kind_issues(spec: FormatSpec, fields: FormatFieldsValue | None) -> list[FieldIssue]:
    expected: FieldsKind = spec.fields_kind
    if expected == "none":
        if fields is None:
            return []
        return [
            FieldIssue(
                code=FieldIssueCode.FIELDS_NOT_ALLOWED,
                path="formatFields",
                message=f"The {spec.slug} video type takes no type-specific fields",
            )
        ]
    if fields is None:
        return [
            FieldIssue(
                code=FieldIssueCode.FIELDS_REQUIRED,
                path="formatFields",
                message=f"The {spec.slug} video type needs {expected} fields",
            )
        ]
    if fields.kind != expected:
        return [
            FieldIssue(
                code=FieldIssueCode.FIELDS_KIND_MISMATCH,
                path="formatFields.kind",
                message=f"The {spec.slug} video type needs {expected} fields, not {fields.kind}",
            )
        ]
    return []


def validate_format_fields(
    spec: FormatSpec, fields: FormatFieldsValue | None, *, now: dt.datetime | None = None
) -> list[FieldIssue]:
    issues = kind_issues(spec, fields)
    if issues:
        return issues
    if isinstance(fields, EventFields) and now is not None and fields.starts_before(now):
        return [
            FieldIssue(
                code=FieldIssueCode.EVENT_IN_PAST,
                path="formatFields.date",
                message="The event date and time are in the past",
            )
        ]
    return []


def cta_text_of(fields: FormatFieldsValue | None) -> str | None:
    if isinstance(fields, ProductFields | EventFields):
        return fields.cta_text
    return None


def quotes_of(fields: FormatFieldsValue | None) -> tuple[Quote, ...]:
    return tuple(fields.quotes) if isinstance(fields, QuoteFields) else ()


def product_lines(fields: ProductFields) -> list[str]:
    lines = [f"Product name: {fields.product_name}"]
    if fields.url is not None:
        lines.append(f"URL: {fields.url}")
    if fields.key_features:
        lines.append("Key features:")
        lines.extend(f"- {feature}" for feature in fields.key_features)
    if fields.offer is not None:
        lines.append(f"Offer: {fields.offer}")
    lines.append(f"Call to action: {fields.cta_text}")
    return lines


def twelve_hour(clock: dt.time) -> str:
    hour = clock.hour % HALF_DAY_HOURS or HALF_DAY_HOURS
    suffix = "AM" if clock.hour < HALF_DAY_HOURS else "PM"
    return f"{hour}:{clock.minute:02d} {suffix}"


def event_lines(fields: EventFields) -> list[str]:
    lines = [f"Event: {fields.title}", f"Date: {fields.date.isoformat()}"]
    if fields.start_time is not None:
        clock = fields.start_time
        lines.append(f"Start time: {clock.strftime('%H:%M')} ({twelve_hour(clock)}, {fields.timezone})")
    else:
        lines.append(f"Time zone: {fields.timezone}")
    lines.append(f"Place: {fields.place}")
    if fields.cta_text is not None:
        lines.append(f"Call to action: {fields.cta_text}")
    return lines


def table_lines(fields: DataTableFields) -> list[str]:
    lines = [" | ".join(fields.columns)]
    lines.extend(" | ".join(row) for row in fields.rows)
    lines.append(f"Source: {fields.source_note}")
    return lines


def quote_lines(fields: QuoteFields) -> list[str]:
    lines: list[str] = []
    for index, quote in enumerate(fields.quotes, start=1):
        speaker = quote.speaker if quote.role is None else f"{quote.speaker}, {quote.role}"
        lines.append(f"Quote {index}: {quote.text}")
        lines.append(f"Speaker {index}: {speaker}")
    return lines


def fields_text(fields: FormatFieldsValue) -> str:
    match fields:
        case ProductFields():
            lines = product_lines(fields)
        case EventFields():
            lines = event_lines(fields)
        case DataTableFields():
            lines = table_lines(fields)
        case QuoteFields():
            lines = quote_lines(fields)
    return "\n".join(lines)


def cell_value(cell: str) -> float | None:
    matches = list(NUMBER.finditer(cell))
    if len(matches) != 1:
        return None
    return float(normalise_number(matches[0].group()))


def number_text(value: float, decimals: int) -> str:
    return normalise_number(f"{abs(value):.{decimals}f}")


def pair_numbers(first: float, second: float) -> set[str]:
    found = {number_text(second - first, 2), number_text(first + second, 2)}
    if first:
        change = (second - first) / first * PERCENT
        found.update(number_text(change, decimals) for decimals in (0, 1))
    return found


def column_values(fields: DataTableFields, column: int) -> list[float]:
    values = [cell_value(row[column]) for row in fields.rows]
    return [value for value in values if value is not None]


def derived_numbers(fields: FormatFieldsValue | None) -> frozenset[str]:
    if not isinstance(fields, DataTableFields):
        return frozenset()
    found: set[str] = set()
    for column in range(len(fields.columns)):
        values = column_values(fields, column)
        for index, first in enumerate(values):
            for second in values[index + 1 :]:
                found.update(pair_numbers(first, second))
                found.update(pair_numbers(second, first))
        if values:
            found.add(number_text(sum(values), 2))
    return frozenset(found)
