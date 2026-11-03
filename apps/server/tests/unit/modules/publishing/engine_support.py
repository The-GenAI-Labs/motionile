from datetime import datetime
from typing import Any
from uuid import UUID

from tests.fakes.publications import PublicationRig, make_rig
from tests.fakes.publishing import USER

from motionile.modules.media import Aspect
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.ports import PublishableJob
from motionile.modules.publishing.publication_schemas import PublicationCreateRequest, PublicationView, TargetInput


def target_input(account_id: UUID, **fields: Any) -> TargetInput:
    return TargetInput.model_validate({"accountId": account_id, **fields})


async def create(  # noqa: PLR0913
    rig: PublicationRig,
    job: PublishableJob,
    accounts: list[UUID],
    *,
    user_id: UUID = USER,
    master_caption: str | None = "A short video about TCP",
    scheduled_at: datetime | None = None,
    timezone: str = "UTC",
    **fields: Any,
) -> PublicationView:
    request = PublicationCreateRequest(
        job_id=job.id,
        master_caption=master_caption,
        scheduled_at=scheduled_at,
        timezone=timezone,
        targets=[target_input(account, **fields) for account in accounts],
    )
    return await rig.service.create(user_id, request)


async def funded_rig(
    platforms: tuple[Platform, ...] = (Platform.YOUTUBE, Platform.DEVTO), funds: int = 1_000
) -> PublicationRig:
    rig = make_rig(platforms)
    await rig.grant(USER, funds)
    return rig


async def single_target(
    platform: Platform = Platform.YOUTUBE, *, price: int = 0, aspects: tuple[Aspect, ...] = (Aspect.LANDSCAPE,)
) -> tuple[PublicationRig, PublicationView]:
    rig = await funded_rig((platform,))
    rig.runtime.credits[platform] = price
    job = rig.add_job(aspects=aspects)
    account = rig.add_account(platform)
    view = await create(rig, job, [account], aspect="16:9")
    return rig, view
