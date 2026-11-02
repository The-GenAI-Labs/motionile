from collections.abc import Sequence
from dataclasses import dataclass, field
from uuid import UUID, uuid5

from pydantic import BaseModel

from evals.prompts import PROMPT_NAMESPACE
from motionile.engine.ai.llm.models import CallContext, Embedder, LlmCall, LlmClient, LlmResult, LlmTask
from motionile.engine.ai.ports import JobSnapshot, SkillUse, SourceUse
from motionile.engine.ai.references.ports import WebIngestResult, WebPageSource


@dataclass(frozen=True, slots=True)
class CapturedCall:
    task: LlmTask
    system: tuple[str, ...]
    user: tuple[str, ...]
    output: str

    @property
    def prompt(self) -> str:
        return "\n".join([*self.system, *self.user])


class CapturingLlm:
    def __init__(self, inner: LlmClient) -> None:
        self._inner = inner
        self.calls: list[CapturedCall] = []

    async def generate[OutputT: BaseModel](self, call: LlmCall, output: type[OutputT]) -> LlmResult[OutputT]:
        result = await self._inner.generate(call, output)
        self.calls.append(
            CapturedCall(
                task=call.task,
                system=tuple(call.system_blocks),
                user=tuple(block for block in call.user_blocks if isinstance(block, str)),
                output=result.output.model_dump_json(by_alias=True),
            )
        )
        return result

    def prompts(self) -> list[str]:
        return [call.prompt for call in self.calls]

    def outputs(self) -> list[str]:
        return [call.output for call in self.calls]


class CapturingEmbedder:
    def __init__(self, inner: Embedder) -> None:
        self._inner = inner
        self.texts: list[str] = []

    @property
    def model(self) -> str:
        return self._inner.model

    @property
    def dimensions(self) -> int:
        return self._inner.dimensions

    async def embed(self, texts: Sequence[str], context: CallContext) -> list[list[float]]:
        self.texts.extend(texts)
        return await self._inner.embed(texts, context)


@dataclass(frozen=True, slots=True)
class RecordedContext:
    job_id: UUID
    memories: tuple[UUID, ...]
    sources: tuple[SourceUse, ...]
    skills: tuple[SkillUse, ...]


@dataclass(slots=True)
class RecordingContext:
    records: list[RecordedContext] = field(default_factory=list[RecordedContext])

    async def record(
        self,
        job_id: UUID,
        *,
        memories: Sequence[UUID],
        sources: Sequence[SourceUse],
        skills: Sequence[SkillUse],
    ) -> None:
        self.records.append(RecordedContext(job_id, tuple(memories), tuple(sources), tuple(skills)))

    @property
    def memory_ids(self) -> set[UUID]:
        return {memory_id for record in self.records for memory_id in record.memories}

    @property
    def source_ids(self) -> set[UUID]:
        return {source.source_id for record in self.records for source in record.sources if source.source_id}

    @property
    def skill_ids(self) -> set[UUID]:
        return {skill.skill_id for record in self.records for skill in record.skills if skill.skill_id}


@dataclass(slots=True)
class RecordingGateway:
    calls: list[tuple[str, str | None]] = field(default_factory=list[tuple[str, str | None]])

    async def search_and_ingest(self, job: JobSnapshot, *, query: str, topic: str | None) -> WebIngestResult:
        self.calls.append((query, topic))
        identity = uuid5(PROMPT_NAMESPACE, f"web:{job.id}")
        return WebIngestResult(sources=(WebPageSource(identity, "Fixture page", "https://example.org/fixture"),))
