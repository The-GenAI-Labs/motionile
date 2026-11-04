from collections.abc import Collection
from dataclasses import dataclass, field
from uuid import UUID, uuid4

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from tests.unit.engine.ai.posts.support import RecordingGuard, material
from tests.unit.engine.ai.support import USAGE, ScriptedClient, StaticPrompts

from motionile.engine.ai.articles import ArticleGenerator
from motionile.engine.ai.captions import CaptionGenerator
from motionile.engine.ai.llm.models import LlmCall, LlmResult
from motionile.engine.ai.material import PostMaterial
from motionile.engine.ai.storyboard import Storyboard
from motionile.modules.knowledge import RetrievedPassage
from motionile.modules.publishing.captions_material import JobRef
from motionile.modules.publishing.exceptions import PublicationJobNotFoundError


@dataclass
class FakeMaterials:
    owner: UUID
    posts: PostMaterial = field(default_factory=lambda: material(cited=True, with_code=True))
    loaded: list[JobRef] = field(default_factory=list[JobRef])

    async def load(self, session: AsyncSession, job: JobRef) -> PostMaterial:
        del session
        if job.user_id != self.owner:
            raise PublicationJobNotFoundError
        self.loaded.append(job)
        return self.posts


@dataclass
class FakeEngine:
    client: "ScriptedClient | ByTypeClient"
    guard: RecordingGuard = field(default_factory=RecordingGuard)
    prompts: StaticPrompts = field(default_factory=StaticPrompts)
    publications: list[UUID | None] = field(default_factory=list[UUID | None])

    def captions(self, publication_id: UUID | None) -> CaptionGenerator:
        self.publications.append(publication_id)
        return CaptionGenerator(self.client, self.prompts, self.guard)

    def articles(self, publication_id: UUID | None) -> ArticleGenerator:
        self.publications.append(publication_id)
        return ArticleGenerator(self.client, self.prompts, self.guard)


def scripted(*outputs: BaseModel | Exception) -> FakeEngine:
    return FakeEngine(ScriptedClient(*outputs))


@dataclass(frozen=True)
class FakeStoryboardView:
    content: Storyboard


@dataclass
class FakeStoryboards:
    view: FakeStoryboardView
    calls: list[tuple[UUID, UUID]] = field(default_factory=list[tuple[UUID, UUID]])

    async def storyboard(self, session: AsyncSession, user_id: UUID, job_id: UUID) -> FakeStoryboardView:
        del session
        self.calls.append((user_id, job_id))
        return self.view


@dataclass
class FakeChunks:
    passages: dict[UUID, RetrievedPassage]
    requests: list[tuple[UUID, frozenset[UUID]]] = field(default_factory=list[tuple[UUID, frozenset[UUID]]])

    async def chunks_by_ids(
        self, session: AsyncSession, *, user_id: UUID, chunk_ids: Collection[UUID]
    ) -> dict[UUID, RetrievedPassage]:
        del session
        self.requests.append((user_id, frozenset(chunk_ids)))
        return {chunk: self.passages[chunk] for chunk in chunk_ids if chunk in self.passages}


@dataclass
class FakeTimings:
    values: dict[str, int]
    asked: list[tuple[UUID, UUID]] = field(default_factory=list[tuple[UUID, UUID]])

    async def durations(self, user_id: UUID, job_id: UUID) -> dict[str, int]:
        self.asked.append((user_id, job_id))
        return self.values


def passage(chunk_id: UUID, text: str, *, flagged: bool = False) -> RetrievedPassage:
    return RetrievedPassage(
        chunk_id=chunk_id,
        source_id=uuid4(),
        source_title="Source title",
        source_uri="https://example.org/source",
        heading="Heading",
        text=text,
        token_count=10,
        flagged=flagged,
    )


class ByTypeClient:
    def __init__(self, *answers: BaseModel) -> None:
        self._answers = {type(answer): answer for answer in answers}
        self.calls: list[LlmCall] = []

    async def generate[OutputT: BaseModel](self, call: LlmCall, output: type[OutputT]) -> LlmResult[OutputT]:
        self.calls.append(call)
        answer = self._answers[output]
        if not isinstance(answer, output):
            raise TypeError("the scripted answer does not match the requested model")
        return LlmResult(output=answer, usage=USAGE, attempts=1, fallback_used=False)


def typed(*answers: BaseModel) -> FakeEngine:
    return FakeEngine(ByTypeClient(*answers))
