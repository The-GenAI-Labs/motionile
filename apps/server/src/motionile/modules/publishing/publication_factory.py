from motionile.core.resources import Resources
from motionile.modules.credits import CreditsService
from motionile.modules.generation import RuntimeSettings, generation_service_for, share_service_for
from motionile.modules.media import media_service_for
from motionile.modules.publishing.admin_repository import SqlAdminPublishingRepository
from motionile.modules.publishing.admin_service import AdminPublishingService
from motionile.modules.publishing.conclusion import Concluder
from motionile.modules.publishing.dispatch import ProcrastinateDispatch
from motionile.modules.publishing.factory import accounts_service_for, registry_for
from motionile.modules.publishing.job_catalog import GenerationJobCatalog
from motionile.modules.publishing.media_gateway import MediaGateway
from motionile.modules.publishing.notify import EmailNotifier
from motionile.modules.publishing.platform_catalog import PlatformCatalog
from motionile.modules.publishing.publication_events import PublicationEvents
from motionile.modules.publishing.publication_repository import SqlPublicationRepository
from motionile.modules.publishing.publication_service import PublicationsService
from motionile.modules.publishing.publication_support import PublicationDeps
from motionile.modules.publishing.publish_flow import PublishFlow
from motionile.modules.publishing.reconciler import Reconciler
from motionile.modules.publishing.render_pricing import GenerationRenderPricing, PlatformSettingsReader
from motionile.modules.publishing.runtime import PlatformFlagGate, PlatformPublishingRuntime
from motionile.modules.publishing.scheduler import Dispatcher
from motionile.modules.publishing.share_links import GenerationShareLinks
from motionile.modules.publishing.target_credits import TargetCredits
from motionile.modules.publishing.target_runner import RunnerDeps, TargetRunner
from motionile.modules.publishing.throttle import RedisThrottle


def publication_events_for(resources: Resources) -> PublicationEvents:
    return PublicationEvents(resources.redis_store)


def publication_deps_for(resources: Resources) -> PublicationDeps:
    return PublicationDeps(
        transaction=resources.database.transaction,
        store_factory=SqlPublicationRepository,
        jobs=GenerationJobCatalog(generation_service_for(resources)),
        media=MediaGateway(media_service_for(resources)),
        accounts=accounts_service_for(resources),
        credits=TargetCredits(CreditsService(resources.clock, resources.settings.billing), resources.clock),
        runtime=PlatformPublishingRuntime(resources.redis_store),
        gate=PlatformFlagGate(resources.redis_store),
        pricing=GenerationRenderPricing(RuntimeSettings(PlatformSettingsReader(resources.redis_store))),
        dispatch=ProcrastinateDispatch(),
        feed=publication_events_for(resources),
        clock=resources.clock,
    )


def runner_deps_for(resources: Resources) -> RunnerDeps:
    return RunnerDeps(
        base=publication_deps_for(resources),
        shares=GenerationShareLinks(share_service_for(resources)),
        throttle=RedisThrottle(resources.redis_store),
        notifier=EmailNotifier(resources),
    )


def concluder_for(deps: RunnerDeps) -> Concluder:
    return Concluder(
        deps.base.store_factory,
        deps.base.dispatch,
        deps.base.feed,
        deps.notifier,
        deps.base.clock,
        settlement=deps.base.settlement,
    )


def publications_service_for(resources: Resources) -> PublicationsService:
    return PublicationsService(publication_deps_for(resources))


def publish_flow_for(resources: Resources) -> PublishFlow:
    deps = publication_deps_for(resources)
    return PublishFlow(deps, PublicationsService(deps))


def runner_for(resources: Resources) -> TargetRunner:
    deps = runner_deps_for(resources)
    return TargetRunner(deps, concluder_for(deps))


def reconciler_for(resources: Resources) -> Reconciler:
    deps = runner_deps_for(resources)
    return Reconciler(deps, concluder_for(deps))


def dispatcher_for(resources: Resources) -> Dispatcher:
    deps = publication_deps_for(resources)
    return Dispatcher(deps, PublishFlow(deps, PublicationsService(deps)))


def platform_catalog_for(resources: Resources) -> PlatformCatalog:
    return PlatformCatalog(
        resources.database.transaction,
        SqlPublicationRepository,
        registry_for(resources),
        PlatformFlagGate(resources.redis_store),
    )


def admin_publishing_for(resources: Resources) -> AdminPublishingService:
    return AdminPublishingService(
        resources.database.transaction,
        SqlAdminPublishingRepository,
        SqlPublicationRepository,
        ProcrastinateDispatch(),
        resources.clock,
    )
