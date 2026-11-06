from dataclasses import dataclass
from typing import Annotated, Final

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from pydantic.alias_generators import to_camel


@dataclass(frozen=True, slots=True)
class UntrustedMarker:
    subject: str = "mcp_input"


UNTRUSTED: Final = UntrustedMarker()

MAX_PAGE_SIZE: Final = 50
DEFAULT_PAGE_SIZE: Final = 20
IDEMPOTENCY_KEY_PATTERN: Final = r"^[\x21-\x7E]{8,128}$"
MAX_CREDITS_CEILING: Final = 1_000_000


class ToolInput(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
        extra="forbid",
        str_strip_whitespace=True,
        frozen=True,
    )


class ToolOutput(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
        extra="forbid",
        frozen=True,
    )


class EmptyInput(ToolInput):
    pass


type Cursor = Annotated[str, StringConstraints(min_length=1, max_length=512)]
type PageSize = Annotated[int, Field(ge=1, le=MAX_PAGE_SIZE)]
type IdempotencyKey = Annotated[
    str,
    StringConstraints(pattern=IDEMPOTENCY_KEY_PATTERN),
    Field(description="A unique value you choose for this request; repeating it returns the original result"),
]
type MaxCredits = Annotated[
    int,
    Field(ge=0, le=MAX_CREDITS_CEILING, description="The most credits you allow this call to spend"),
]
type Slug = Annotated[str, StringConstraints(min_length=1, max_length=120, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]
type UntrustedText = Annotated[str, UNTRUSTED]


class PageInput(ToolInput):
    cursor: Cursor | None = Field(default=None, description="The nextCursor of a previous page")
    limit: PageSize = Field(default=DEFAULT_PAGE_SIZE, description="Items per page")


class PageInfo(ToolOutput):
    next_cursor: str | None = Field(default=None, description="Pass as cursor to get the next page; null on the last")
