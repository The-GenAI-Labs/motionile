from uuid import UUID

from motionile.core.resources import Resources
from motionile.engine.ai.graphs.state import PipelineState
from motionile.engine.ai.nodes.finalize import run_finalize
from motionile.modules.generation.factory import generation_service_for
from motionile.modules.generation.runtime_settings import PlatformSettingsReader, RuntimeSettings
from motionile.modules.generation.sweepers import Sweeper
from motionile.modules.media import media_service_for


class FinalizeCompleter:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    async def complete(self, job_id: UUID) -> None:
        from motionile.modules.generation.pipeline_deps import build_dependencies  # noqa: PLC0415

        deps = await build_dependencies(self._resources, job_id)
        await run_finalize(deps, PipelineState(job_id=str(job_id)))


def sweeper_for(resources: Resources) -> Sweeper:
    return Sweeper(
        resources.database.transaction,
        generation_service_for(resources),
        RuntimeSettings(PlatformSettingsReader(resources.redis_store)),
        resources.clock,
        media_service_for(resources),
        FinalizeCompleter(resources),
    )
