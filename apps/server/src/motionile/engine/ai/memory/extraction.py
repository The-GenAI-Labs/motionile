from typing import Annotated, Final

from pydantic import Field, StringConstraints

from motionile.engine.ai.base import AiModel
from motionile.engine.ai.memory.models import MemoryKindName

MAX_CANDIDATE_CHARS: Final = 500
MAX_RAW_CANDIDATES: Final = 10

type CandidateContent = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_CANDIDATE_CHARS)
]


class MemoryCandidate(AiModel):
    kind: MemoryKindName
    content: CandidateContent


class MemoryExtraction(AiModel):
    candidates: Annotated[list[MemoryCandidate], Field(max_length=MAX_RAW_CANDIDATES)]
