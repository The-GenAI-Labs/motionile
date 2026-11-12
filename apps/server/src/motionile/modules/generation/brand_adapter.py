from typing import Protocol
from uuid import UUID

import structlog

from motionile.engine.ai.ports import JobBrand, JobSnapshot
from motionile.modules.brand import BrandProfileNotFoundError, ResolvedBrand

logger = structlog.get_logger(__name__)


class BrandResolver(Protocol):
    async def resolve_for_job(self, user_id: UUID, brand_profile_id: UUID | None) -> ResolvedBrand | None: ...


def job_brand(resolved: ResolvedBrand) -> JobBrand:
    plan = resolved.pronunciation
    return JobBrand(
        profile_id=resolved.profile_id,
        tokens=resolved.tokens,
        copy_rules=resolved.copy_rules,
        pronunciation=None if plan.is_empty else plan,
    )


class ServiceBrandLookup:
    def __init__(self, brands: BrandResolver) -> None:
        self._brands = brands

    async def resolve(self, job: JobSnapshot) -> JobBrand | None:
        profile_id = job.options.brand_profile_id
        if profile_id is None:
            return None
        try:
            resolved = await self._brands.resolve_for_job(job.user_id, profile_id)
        except BrandProfileNotFoundError:
            logger.info("generation.brand_unavailable", job_id=str(job.id))
            return None
        return job_brand(resolved) if resolved is not None else None
