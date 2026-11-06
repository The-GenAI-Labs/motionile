from collections.abc import Callable, Collection
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.engine.ai.material import PostMaterial, SourceMaterial, material_from
from motionile.engine.ai.storyboard import Storyboard
from motionile.engine.ai.storyboard_v3 import StoryboardV3
from motionile.engine.brand import BrandCopyRules
from motionile.modules.knowledge import RetrievedPassage
from motionile.modules.publishing.captions_repository import SceneTimings, SqlSceneTimings
from motionile.modules.publishing.ports import JobCatalog


@dataclass(frozen=True, slots=True)
class JobRef:
    user_id: UUID
    job_id: UUID
    publication_id: UUID | None = None


class MaterialSource(Protocol):
    async def load(self, session: AsyncSession, job: JobRef) -> PostMaterial: ...


class StoryboardContent(Protocol):
    @property
    def content(self) -> Storyboard | StoryboardV3: ...


class StoryboardReader(Protocol):
    async def storyboard(self, session: AsyncSession, user_id: UUID, job_id: UUID) -> StoryboardContent: ...


class SourceChunks(Protocol):
    async def chunks_by_ids(
        self, session: AsyncSession, *, user_id: UUID, chunk_ids: Collection[UUID]
    ) -> dict[UUID, RetrievedPassage]: ...


class BrandCopySource(Protocol):
    async def copy_rules(self, session: AsyncSession, job: JobRef) -> BrandCopyRules | None: ...


class ResolvedCopy(Protocol):
    @property
    def copy_rules(self) -> BrandCopyRules: ...


class BrandResolver(Protocol):
    async def resolve_in(
        self, session: AsyncSession, user_id: UUID, brand_profile_id: UUID | None
    ) -> ResolvedCopy | None: ...


class JobBrandCopy:
    def __init__(self, catalog: JobCatalog, brands: BrandResolver) -> None:
        self._catalog = catalog
        self._brands = brands

    async def copy_rules(self, session: AsyncSession, job: JobRef) -> BrandCopyRules | None:
        publishable = await self._catalog.publishable(session, job.user_id, job.job_id)
        if publishable.brand_profile_id is None:
            return None
        resolved = await self._brands.resolve_in(session, job.user_id, publishable.brand_profile_id)
        return resolved.copy_rules if resolved is not None else None


class GenerationMaterialSource:
    def __init__(
        self,
        catalog: JobCatalog,
        generation: StoryboardReader,
        chunks: SourceChunks,
        timings: Callable[[AsyncSession], SceneTimings] = SqlSceneTimings,
    ) -> None:
        self._catalog = catalog
        self._generation = generation
        self._chunks = chunks
        self._timings = timings

    async def load(self, session: AsyncSession, job: JobRef) -> PostMaterial:
        await self._catalog.publishable(session, job.user_id, job.job_id)
        view = await self._generation.storyboard(session, job.user_id, job.job_id)
        storyboard = view.content
        wanted = storyboard.cited_chunk_ids
        found = await self._chunks.chunks_by_ids(session, user_id=job.user_id, chunk_ids=wanted) if wanted else {}
        sources = [
            SourceMaterial(str(chunk_id), passage.source_title, passage.source_uri, passage.heading, passage.text)
            for chunk_id in wanted
            if (passage := found.get(chunk_id)) is not None and not passage.flagged
        ]
        durations = await self._timings(session).durations(job.user_id, job.job_id)
        return material_from(storyboard, sources, durations)
