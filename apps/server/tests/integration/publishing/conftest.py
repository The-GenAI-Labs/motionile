from collections.abc import AsyncIterator
from dataclasses import dataclass
from types import ModuleType
from uuid import UUID

import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.platforms import google, linkedin, meta, tiktok, x
from tests.fakes.platforms.world import REDIRECT_BASE, PlatformWorld
from tests.integration.billing_support import client_for
from tests.integration.credit_support import new_clock
from tests.integration.publishing.support import (
    FlagSnapshot,
    PublishingRig,
    build_rig,
    purge_publishing_data,
)
from tests.integration.test_auth import signup

from motionile.core.clock import FrozenClock
from motionile.core.config import PublishingSettings, Settings
from motionile.core.db import after_commit
from motionile.core.events import EventBus
from motionile.core.resources import Resources
from motionile.entrypoints.api import create_app
from motionile.modules.auth import AuthRuntime
from motionile.modules.auth import service as auth_module
from motionile.modules.notifications import FakeDelivery, Notification
from motionile.modules.publishing import accounts_service_for
from motionile.modules.publishing.dependencies import get_accounts_service
from motionile.modules.publishing.events import AccountNeedsReconnect
from motionile.modules.publishing.ports import PublishMedia
from motionile.modules.publishing.providers import graph as graph_module
from motionile.modules.publishing.providers import linkedin as linkedin_module
from motionile.modules.publishing.providers import provider_registry
from motionile.modules.publishing.providers import tiktok as tiktok_module
from motionile.modules.publishing.providers import x as x_module
from motionile.modules.publishing.service import AccountsService

PRIMARY_EMAIL = "publishing-primary@example.com"
OTHER_EMAIL = "publishing-other@example.com"


@pytest.fixture(scope="session")
def settings(settings: Settings) -> Settings:
    publishing = PublishingSettings(
        oauth_redirect_base=REDIRECT_BASE,
        google_client_id=google.CLIENT_ID,
        google_client_secret=SecretStr(google.CLIENT_SECRET),
        linkedin_client_id=linkedin.CLIENT_ID,
        linkedin_client_secret=SecretStr(linkedin.CLIENT_SECRET),
        linkedin_pages_client_id=linkedin.PAGES_CLIENT_ID,
        linkedin_pages_client_secret=SecretStr(linkedin.PAGES_CLIENT_SECRET),
        facebook_app_id=meta.APP_ID,
        facebook_app_secret=SecretStr(meta.APP_SECRET),
        threads_app_id=meta.THREADS_APP_ID,
        threads_app_secret=SecretStr(meta.THREADS_APP_SECRET),
        x_client_id=x.CLIENT_ID,
        x_client_secret=SecretStr(x.CLIENT_SECRET),
        tiktok_client_key=tiktok.CLIENT_KEY,
        tiktok_client_secret=SecretStr(tiktok.CLIENT_SECRET),
    )
    return settings.model_copy(update={"publishing": publishing})


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    async def skip(seconds: float) -> None:
        del seconds

    modules: tuple[ModuleType, ...] = (linkedin_module, x_module, tiktok_module)
    for module in modules:
        monkeypatch.setattr(module, "pause", skip)
    monkeypatch.setattr(graph_module, "real_pause", skip)


async def started_rig(resources: Resources, media: PublishMedia | None = None) -> tuple[PublishingRig, FlagSnapshot]:
    resources.rate_limiter.enabled = False
    clock = new_clock()
    resources.clock = clock
    recorded: list[AccountNeedsReconnect] = []
    bus = EventBus()

    async def remember(event: AccountNeedsReconnect) -> None:
        recorded.append(event)

    bus.subscribe(AccountNeedsReconnect, remember, name="itest.remember_reconnect")
    resources.events = bus
    world = PlatformWorld(clock)
    world.install(resources, provider_registry)
    snapshot = await FlagSnapshot.take(resources.database)
    await purge_publishing_data(resources.database, [])
    built = await build_rig(resources, clock, world, media_override=media)
    built.events = recorded
    return built, snapshot


@pytest.fixture
async def rig(resources: Resources) -> AsyncIterator[PublishingRig]:
    built, snapshot = await started_rig(resources)
    yield built
    await purge_publishing_data(resources.database, [built.owner])
    await snapshot.restore(resources.database)


@dataclass
class PublishingApi:
    rig: PublishingRig
    primary: AsyncClient
    other: AsyncClient
    anonymous: AsyncClient
    primary_id: UUID
    other_id: UUID
    clock: FrozenClock

    @property
    def world(self) -> PlatformWorld:
        return self.rig.world

    @property
    def accounts(self) -> AccountsService:
        return accounts_service_for(self.rig.resources, provider_registry)


@pytest.fixture
async def api(rig: PublishingRig, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[PublishingApi]:
    resources = rig.resources
    inbox = FakeDelivery(resources.redis_store)

    def enqueue(fake_resources: Resources, session: AsyncSession, message: Notification) -> None:
        del fake_resources

        async def deliver() -> None:
            await inbox.record(message)

        after_commit(session, deliver)

    monkeypatch.setattr(auth_module, "enqueue_notification", enqueue)
    app = create_app(resources.settings, resources=resources)
    app.state.auth_runtime = AuthRuntime(resources)
    app.dependency_overrides[get_accounts_service] = lambda: accounts_service_for(resources, provider_registry)
    async with client_for(app) as primary, client_for(app) as other, client_for(app) as anonymous:
        primary_id = UUID(await signup(primary, PRIMARY_EMAIL))
        other_id = UUID(await signup(other, OTHER_EMAIL))
        yield PublishingApi(rig, primary, other, anonymous, primary_id, other_id, rig.clock)
    await purge_publishing_data(resources.database, [primary_id, other_id])
