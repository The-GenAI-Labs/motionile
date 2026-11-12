from dataclasses import dataclass, field
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.captions import FakeMaterials, scripted
from tests.fakes.publishing import USER, PublishingWorld, make_spec
from tests.unit.modules.publishing.engine_support import ScopedOwnership

from motionile.engine.ai.captions import CaptionOutput
from motionile.engine.brand import BrandCopyRules
from motionile.modules.brand import BrandProfileNotFoundError
from motionile.modules.media import Aspect
from motionile.modules.publishing.captions_material import JobBrandCopy, JobRef
from motionile.modules.publishing.captions_service import CaptionService, PostDeps
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.ports import PublishableJob

JOB = uuid4()
PROFILE = uuid4()


def rules() -> BrandCopyRules:
    return BrandCopyRules.model_validate(
        {"tonePreset": "bold", "language": "en", "defaultHashtags": ["webdev"], "bannedWords": ["cheap"]}
    )


@dataclass
class StaticBrandCopy:
    rules: BrandCopyRules | None = None
    error: Exception | None = None
    asked: list[JobRef] = field(default_factory=list[JobRef])

    async def copy_rules(self, session: AsyncSession, job: JobRef) -> BrandCopyRules | None:
        del session
        self.asked.append(job)
        if self.error is not None:
            raise self.error
        return self.rules


def service(brands: StaticBrandCopy, *outputs: CaptionOutput) -> CaptionService:
    world = PublishingWorld()
    world.specs[Platform.INSTAGRAM.value] = make_spec(Platform.INSTAGRAM, caption_max_chars=2200, hashtag_max=5)
    engine = scripted(*outputs)
    deps = PostDeps(
        world.transaction, world.store, FakeMaterials(owner=USER), engine, ScopedOwnership(allow_all=True), brands
    )
    return CaptionService(deps)


def output(caption: str = "How a request travels.") -> CaptionOutput:
    return CaptionOutput.model_validate({"caption": caption, "hashtags": ["http"]})


async def test_the_jobs_brand_shapes_the_caption() -> None:
    brands = StaticBrandCopy(rules())
    captions = service(brands, output())

    draft = await captions.generate(JobRef(USER, JOB), Platform.INSTAGRAM)

    assert brands.asked == [JobRef(USER, JOB)]
    assert draft.hashtags == ["webdev", "http"]


async def test_a_banned_word_in_the_caption_is_removed() -> None:
    captions = service(StaticBrandCopy(rules()), *[output("Cheap fun. How a request travels.")] * 3)

    draft = await captions.generate(JobRef(USER, JOB), Platform.INSTAGRAM)

    assert "cheap" not in draft.text.casefold()


async def test_a_brand_deleted_meanwhile_means_no_brand() -> None:
    brands = StaticBrandCopy(error=BrandProfileNotFoundError())
    captions = service(brands, output())

    draft = await captions.generate(JobRef(USER, JOB), Platform.INSTAGRAM)

    assert draft.hashtags == ["http"]


@dataclass
class OneJob:
    brand_profile_id: UUID | None

    async def publishable(self, session: AsyncSession, user_id: UUID, job_id: UUID) -> PublishableJob:
        del session, user_id
        brand = self.brand_profile_id
        return PublishableJob(job_id, uuid4(), "Title", 1000, (Aspect.LANDSCAPE,), brand_profile_id=brand)


@dataclass(frozen=True)
class Resolved:
    copy_rules: BrandCopyRules


@dataclass
class Resolver:
    asked: list[tuple[UUID, UUID | None]] = field(default_factory=list[tuple[UUID, UUID | None]])

    async def resolve_in(self, session: AsyncSession, user_id: UUID, brand_profile_id: UUID | None) -> Resolved:
        del session
        self.asked.append((user_id, brand_profile_id))
        return Resolved(rules())


async def test_the_brand_comes_from_the_jobs_own_profile() -> None:
    resolver = Resolver()

    found = await JobBrandCopy(OneJob(PROFILE), resolver).copy_rules(AsyncSession(), JobRef(USER, JOB))

    assert found == rules()
    assert resolver.asked == [(USER, PROFILE)]


async def test_a_job_without_a_brand_never_falls_back_to_the_default_profile() -> None:
    resolver = Resolver()

    found = await JobBrandCopy(OneJob(None), resolver).copy_rules(AsyncSession(), JobRef(USER, JOB))

    assert found is None
    assert resolver.asked == []
