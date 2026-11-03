from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.captions import FakeMaterials, scripted
from tests.fakes.publishing import OTHER, USER, PublishingWorld, make_spec
from tests.unit.modules.publishing.engine_support import ScopedOwnership

from motionile.engine.ai.captions import CaptionOutput
from motionile.modules.publishing.captions_llm import PostUsageLedger
from motionile.modules.publishing.captions_material import JobRef
from motionile.modules.publishing.captions_service import CaptionService, PostDeps
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.exceptions import PublicationNotFoundError

JOB = uuid4()
PUBLICATION = uuid4()


def service_with(ownership: ScopedOwnership | None) -> tuple[CaptionService, list[UUID | None]]:
    world = PublishingWorld()
    world.specs["x"] = make_spec(Platform.X, caption_max_chars=280, counting_method="x_weighted")
    engine = scripted(CaptionOutput.model_validate({"caption": "A clear look at HTTP.", "hashtags": ["http"]}))
    deps = PostDeps(world.transaction, world.store, FakeMaterials(owner=USER), engine, ownership)
    return CaptionService(deps), engine.publications


async def test_a_publication_the_user_owns_for_the_job_is_attributed_to_the_usage() -> None:
    captions, publications = service_with(ScopedOwnership({(USER, JOB, PUBLICATION)}))

    await captions.generate(JobRef(USER, JOB, PUBLICATION), Platform.X)

    assert publications == [PUBLICATION]


@pytest.mark.parametrize(
    "reference",
    [JobRef(OTHER, JOB, PUBLICATION), JobRef(USER, uuid4(), PUBLICATION), JobRef(USER, JOB, uuid4())],
)
async def test_a_publication_of_another_user_or_job_is_refused(reference: JobRef) -> None:
    captions, publications = service_with(ScopedOwnership({(USER, JOB, PUBLICATION)}))

    with pytest.raises(PublicationNotFoundError):
        await captions.generate(reference, Platform.X)

    assert publications == []


async def test_a_publication_is_refused_when_no_ownership_check_is_wired() -> None:
    captions, _ = service_with(None)

    with pytest.raises(PublicationNotFoundError):
        await captions.generate(JobRef(USER, JOB, PUBLICATION), Platform.X)


async def test_the_ledger_reports_the_tokens_the_job_used_on_posts() -> None:
    world = PublishingWorld()
    asked: list[UUID] = []

    async def used(session: AsyncSession, job_id: UUID) -> int:
        del session
        asked.append(job_id)
        return 4_321

    ledger = PostUsageLedger(world.transaction, PUBLICATION, used)

    assert await ledger.tokens_used(JOB) == 4_321
    assert asked == [JOB]
