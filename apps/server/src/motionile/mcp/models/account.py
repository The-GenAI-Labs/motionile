from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, JsonValue, StringConstraints

from motionile.mcp.models.common import PageInfo, PageInput, ToolInput, ToolOutput
from motionile.modules.generation import CreateQuoteRequest, CustomQuoteRequest, ReviseQuoteRequest


class ListVoicesInput(PageInput):
    language: Annotated[str, StringConstraints(pattern=r"^[a-z]{2,3}(-[A-Z]{2})?$")] | None = Field(
        default=None, description="Only voices for this language code, such as en"
    )
    kind: Literal["builtin", "cloned"] | None = Field(default=None, description="Only built-in or only cloned voices")


class VoiceItem(ToolOutput):
    id: str
    name: str
    kind: str
    language: str
    tags: list[str]
    is_default: bool
    preview_url: str | None


class VoiceList(PageInfo):
    voices: list[VoiceItem]
    default_voice_id: str | None


class GetCreditsInput(ToolInput):
    pass


class ExpiringCredits(ToolOutput):
    credits: int
    expires_at: str


class DailyLimit(ToolOutput):
    limit: int | None
    remaining: int | None


class Wallet(ToolOutput):
    available: int
    reserved: int
    balance: int
    expiring_soon: list[ExpiringCredits]


class CreditBalance(ToolOutput):
    available: int
    reserved: int
    balance: int
    expiring_soon: list[ExpiringCredits]
    daily_limit: DailyLimit
    credits_url: str


class PublishQuoteRequest(ToolInput):
    kind: Literal["publish"]
    publication_id: UUID = Field(description="A draft from draft_publication")


type QuoteInput = Annotated[
    CreateQuoteRequest | CustomQuoteRequest | ReviseQuoteRequest | PublishQuoteRequest,
    Field(discriminator="kind"),
]


class EstimateInput(ToolInput):
    request: QuoteInput = Field(
        description="What to price: create (Motionile AI), custom (your own storyboard), revise or publish"
    )


class Quote(ToolOutput):
    kind: str
    credits: int
    available_credits: int
    affordable: bool
    breakdown: dict[str, JsonValue]


class EstimateResult(ToolOutput):
    kind: str
    credits: int
    available_credits: int
    affordable: bool
    fits_daily_limit: bool
    remaining_daily_credits: int | None
    breakdown: dict[str, JsonValue]
