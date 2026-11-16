from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Annotated, Final, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from pydantic.alias_generators import to_camel

from motionile.engine.audio.models import WordTiming
from motionile.engine.studio import AssetKind, PublicOp, StudioOp, TimelineDocument

AGENT_PROMPT_KEY: Final = "studio.agent"
AGENT_STAGE: Final = "studio_agent"
AGENT_GUARD_STAGE: Final = "studio_agent_guard"
MAX_REPLY_CHARS: Final = 1200
MAX_SUMMARY_CHARS: Final = 200
MAX_AGENT_OPS: Final = 100
MAX_MESSAGE_CHARS: Final = 2000
MAX_STEPS: Final = 3
MAX_TRANSCRIPT_WORDS: Final = 4000

type TranscriptState = Literal["ready", "pending", "unavailable", "none"]


class AgentOutput(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
        extra="forbid",
        frozen=True,
    )

    reply: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_REPLY_CHARS)]
    summary: Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_SUMMARY_CHARS)] = ""
    ops: Annotated[list[StudioOp], Field(max_length=MAX_AGENT_OPS)] = Field(default_factory=list[StudioOp])


@dataclass(frozen=True, slots=True)
class AgentAsset:
    id: str
    kind: AssetKind
    source: str
    duration_ms: int | None
    has_audio: bool
    transcript: TranscriptState


@dataclass(frozen=True, slots=True)
class AgentTurnRequest:
    user_id: UUID
    turn_id: UUID
    message: str
    document: TimelineDocument
    assets: Sequence[AgentAsset]
    transcripts: Mapping[str, Sequence[WordTiming]] = field(default_factory=dict[str, Sequence[WordTiming]])
    max_steps: int = MAX_STEPS
    token_budget: int = 20_000


@dataclass(frozen=True, slots=True)
class AgentTurnResult:
    reply: str
    summary: str
    ops: tuple[PublicOp, ...]
    document: TimelineDocument
    steps: int
    tokens: int


class AgentInputRefusedError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class AgentOpsRejectedError(Exception):
    def __init__(self, code: str, message: str, steps: int) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.steps = steps


class AgentBudgetExceededError(Exception):
    def __init__(self, steps: int) -> None:
        super().__init__("the turn token budget is spent")
        self.steps = steps
