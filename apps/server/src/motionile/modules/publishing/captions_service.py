import asyncio
from collections.abc import Callable, Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Final, Protocol
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.ids import new_id
from motionile.engine.ai.articles import ARTICLE_STAGE, ArticleDraft, ArticleRequest, markdown_to_html
from motionile.engine.ai.captions import (
    CAPTION_STAGE,
    CaptionDraft,
    CaptionLimits,
    CaptionRequest,
    InstructionsRefusedError,
)
from motionile.engine.ai.llm.models import CallContext, LlmError
from motionile.engine.ai.material import PostMaterial
from motionile.engine.brand import BrandCopyRules
from motionile.modules.brand import BrandProfileNotFoundError
from motionile.modules.generation import AiUnavailableError, InputRefusedError
from motionile.modules.publishing.captions_exceptions import NotAnArticlePlatformError
from motionile.modules.publishing.captions_limits import instructions_of, limits_of, tone_of
from motionile.modules.publishing.captions_llm import PostEngine
from motionile.modules.publishing.captions_material import BrandCopySource, JobRef, MaterialSource
from motionile.modules.publishing.domain import ContentKind, Platform
from motionile.modules.publishing.exceptions import PlatformSpecNotFoundError, PublicationNotFoundError
from motionile.modules.publishing.models import PlatformSpec
from motionile.modules.publishing.publication_repository import PublicationStore
from motionile.modules.publishing.repository import PublishingStore

CAPTION_CALL: Final = "captions"
ARTICLE_CALL: Final = "articles"

type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type StoreFactory = Callable[[AsyncSession], PublishingStore]


class PublicationOwnership(Protocol):
    async def owns(self, session: AsyncSession, user_id: UUID, job_id: UUID, publication_id: UUID) -> bool: ...


class RepositoryOwnership:
    def __init__(self, store_factory: Callable[[AsyncSession], PublicationStore]) -> None:
        self._store_factory = store_factory

    async def owns(self, session: AsyncSession, user_id: UUID, job_id: UUID, publication_id: UUID) -> bool:
        publication = await self._store_factory(session).get_publication(user_id, publication_id)
        return publication is not None and publication.job_id == job_id


@dataclass(frozen=True, slots=True)
class PostDeps:
    transaction: Transaction
    store_factory: StoreFactory
    materials: MaterialSource
    engine: PostEngine
    publications: PublicationOwnership | None = None
    brands: BrandCopySource | None = None


@dataclass(frozen=True, slots=True)
class PostInputs:
    spec: PlatformSpec
    limits: CaptionLimits
    material: PostMaterial
    brand: BrandCopyRules | None = None


async def brand_rules(deps: PostDeps, session: AsyncSession, job: JobRef) -> BrandCopyRules | None:
    if deps.brands is None:
        return None
    try:
        return await deps.brands.copy_rules(session, job)
    except BrandProfileNotFoundError:
        return None


def call_context(job: JobRef, kind: str, stage: str, platform: Platform) -> CallContext:
    return CallContext(
        user_id=job.user_id,
        job_id=job.job_id,
        stage=stage,
        call_key=f"{kind}:{job.job_id}:{platform.value}:{new_id()}",
    )


async def load_inputs(deps: PostDeps, job: JobRef, platform: Platform) -> PostInputs:
    async with deps.transaction() as session:
        if job.publication_id is not None and not (
            deps.publications is not None
            and await deps.publications.owns(session, job.user_id, job.job_id, job.publication_id)
        ):
            raise PublicationNotFoundError
        material = await deps.materials.load(session, job)
        brand = await brand_rules(deps, session, job)
        spec = await deps.store_factory(session).get_spec(platform.value)
    if spec is None:
        raise PlatformSpecNotFoundError
    return PostInputs(spec, limits_of(spec), material, brand)


class CaptionService:
    def __init__(self, deps: PostDeps) -> None:
        self._deps = deps

    async def generate(
        self,
        job: JobRef,
        platform: Platform,
        target_settings: Mapping[str, JsonValue] | None = None,
        instructions: str | None = None,
    ) -> CaptionDraft:
        inputs = await load_inputs(self._deps, job, platform)
        request = CaptionRequest(
            material=inputs.material,
            limits=inputs.limits,
            context=call_context(job, CAPTION_CALL, CAPTION_STAGE, platform),
            tone=tone_of(target_settings),
            instructions=instructions_of(instructions),
            brand=inputs.brand,
        )
        try:
            return await self._deps.engine.captions(job.publication_id).generate(request)
        except InstructionsRefusedError as error:
            raise InputRefusedError(error.code) from None
        except LlmError as error:
            raise AiUnavailableError(error.code) from None


class ArticleService:
    def __init__(self, deps: PostDeps) -> None:
        self._deps = deps

    async def generate(
        self,
        job: JobRef,
        platform: Platform,
        instructions: str | None = None,
        *,
        tone: str | None = None,
    ) -> ArticleDraft:
        inputs = await load_inputs(self._deps, job, platform)
        if ContentKind(inputs.spec.content_kind) is not ContentKind.ARTICLE:
            raise NotAnArticlePlatformError
        request = ArticleRequest(
            material=inputs.material,
            limits=inputs.limits,
            context=call_context(job, ARTICLE_CALL, ARTICLE_STAGE, platform),
            tone=tone_of({"tone": tone}),
            instructions=instructions_of(instructions),
            brand=inputs.brand,
        )
        try:
            return await self._deps.engine.articles(job.publication_id).generate(request)
        except InstructionsRefusedError as error:
            raise InputRefusedError(error.code) from None
        except LlmError as error:
            raise AiUnavailableError(error.code) from None

    @staticmethod
    async def render(markdown: str) -> str:
        return await asyncio.to_thread(markdown_to_html, markdown)
