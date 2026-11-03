from collections.abc import AsyncIterator
from dataclasses import dataclass
from uuid import UUID

import pytest
from redis.asyncio import Redis
from sqlalchemy import text
from tests.fakes.publications import (
    FakeJobs,
    FakeMedia,
    FakeNotifier,
    FakeShares,
    RecordingDispatch,
    RecordingFeed,
    StaticPricing,
    StaticPublicationRuntime,
)
from tests.fakes.publishing import StaticFlagGate
from tests.integration.publishing.support import FlagSnapshot, persist_renditions, purge_publishing_data

from motionile.core.db import Database
from motionile.core.ids import new_id
from motionile.core.redis import RedisStore
from motionile.core.resources import Resources
from motionile.modules.credits import CreditsService, GrantCommand
from motionile.modules.media import Aspect
from motionile.modules.publishing import accounts_service_for
from motionile.modules.publishing.conclusion import Concluder
from motionile.modules.publishing.domain import GLOBAL_PUBLISHING_FLAG, Platform
from motionile.modules.publishing.ports import PublishableJob
from motionile.modules.publishing.providers import (
    AccountIdentity,
    PostState,
    ProviderCallError,
    ProviderRegistry,
    Stage,
    StatusResult,
)
from motionile.modules.publishing.providers.fake import FakeScript, register_fake_provider
from motionile.modules.publishing.publication_repository import SqlPublicationRepository
from motionile.modules.publishing.publication_schemas import PublicationCreateRequest, TargetInput
from motionile.modules.publishing.publication_service import PublicationsService
from motionile.modules.publishing.publication_support import PublicationDeps
from motionile.modules.publishing.publish_flow import PublishFlow
from motionile.modules.publishing.reconciler import Reconciler
from motionile.modules.publishing.target_credits import TargetCredits
from motionile.modules.publishing.target_runner import RunnerDeps, TargetRunner
from motionile.modules.publishing.throttle import RedisThrottle

PRICE = 2
FUNDS = 50


@dataclass
class Stack:
    database: Database
    owner: UUID
    account_id: UUID
    job: PublishableJob
    script: FakeScript
    dispatch: RecordingDispatch
    media: FakeMedia
    notifier: FakeNotifier
    ledger: CreditsService
    service: PublicationsService
    flow: PublishFlow
    runner: TargetRunner
    reconciler: Reconciler

    async def pump(self) -> None:
        while self.dispatch.queue:
            item = self.dispatch.queue.pop(0)
            runner = self.runner.run if item.kind == "run" else self.reconciler.run
            await runner(item.user_id, item.publication_id, item.target_id)

    async def scalar(self, statement: str, **values: object) -> object:
        async with self.database.transaction() as session:
            return await session.scalar(text(statement), values)

    async def create(self) -> UUID:
        view = await self.service.create(
            self.owner,
            PublicationCreateRequest(
                job_id=self.job.id,
                master_caption="Hello",
                targets=[TargetInput(account_id=self.account_id, aspect=Aspect.LANDSCAPE, caption="Hello")],
            ),
        )
        return view.id


@pytest.fixture
async def stack(resources: Resources, redis_client: Redis) -> AsyncIterator[Stack]:
    database = resources.database
    snapshot = await FlagSnapshot.take(database)
    await purge_publishing_data(database, [])
    registry = ProviderRegistry()
    script = FakeScript(now=resources.clock.now())
    register_fake_provider(registry, Platform.DEVTO, script)
    script.identities = [AccountIdentity(external_id="devto-1", handle="@motion", display_name="Motion")]
    owner = new_id()
    async with database.transaction() as session:
        await session.execute(text("INSERT INTO users (id) VALUES (:id)"), {"id": owner})
        await session.execute(
            text(
                "INSERT INTO platform_specs (platform, display_name, kind, content_kind, is_enabled, aspects, "
                "max_duration_ms, max_size_bytes, caption_max_chars, title_max_chars, rate_limit_per_hour) VALUES "
                "('devto', 'Dev.to', 'api_key', 'article', true, ARRAY['16:9'], 120000, 1000000000, 5000, 128, 60)"
            )
        )
        await session.execute(
            text(
                "INSERT INTO jobs (id, user_id, source, query, status, completed_at) VALUES "
                "(:id, :user, 'query', 'How does TCP work?', 'completed', now())"
            ),
            {"id": (job_id := new_id()), "user": owner},
        )
    for key in (GLOBAL_PUBLISHING_FLAG, Platform.DEVTO.flag_key):
        async with database.transaction() as session:
            await session.execute(
                text(
                    "INSERT INTO feature_flags (key, description, enabled, rollout_percentage, rules) VALUES "
                    "(:key, 'test', true, 100, '[]'::jsonb) ON CONFLICT (key) DO UPDATE SET enabled = true, "
                    "rollout_percentage = 100"
                ),
                {"key": key},
            )
    accounts = accounts_service_for(resources, registry)
    connected = await accounts.connect_with_key(owner, Platform.DEVTO, {"api_key": "valid-key-0123456789"})
    ledger = CreditsService(resources.clock, resources.settings.billing)
    async with database.transaction() as session:
        await ledger.grant(session, GrantCommand(owner, FUNDS, "promo", f"fund:{owner}"))
    media = FakeMedia()
    render_id = media.add_render(owner, (Aspect.LANDSCAPE,))
    await persist_renditions(database, media)
    job = PublishableJob(job_id, render_id, "How does TCP work?", 60_000, (Aspect.LANDSCAPE,))
    jobs = FakeJobs()
    jobs.add(owner, job)
    runtime = StaticPublicationRuntime()
    runtime.credits[Platform.DEVTO] = PRICE
    dispatch = RecordingDispatch()
    feed = RecordingFeed()
    notifier = FakeNotifier()
    deps = PublicationDeps(
        transaction=database.transaction,
        store_factory=SqlPublicationRepository,
        jobs=jobs,
        media=media,
        accounts=accounts,
        credits=TargetCredits(ledger, resources.clock),
        runtime=runtime,
        gate=StaticFlagGate({GLOBAL_PUBLISHING_FLAG, Platform.DEVTO.flag_key}),
        pricing=StaticPricing(),
        dispatch=dispatch,
        feed=feed,
        clock=resources.clock,
    )
    runner_deps = RunnerDeps(
        base=deps,
        shares=FakeShares(),
        throttle=RedisThrottle(RedisStore(redis_client, resources.redis_store.keys)),
        notifier=notifier,
    )
    concluder = Concluder(SqlPublicationRepository, dispatch, feed, notifier, resources.clock)
    service = PublicationsService(deps)
    built = Stack(
        database,
        owner,
        connected.id,
        job,
        script,
        dispatch,
        media,
        notifier,
        ledger,
        service,
        PublishFlow(deps, service),
        TargetRunner(runner_deps, concluder),
        Reconciler(runner_deps, concluder),
    )
    yield built
    await purge_publishing_data(database, [owner])
    await snapshot.restore(database)


async def test_a_publication_runs_end_to_end_and_settles_its_credits(stack: Stack) -> None:
    publication_id = await stack.create()

    published = await stack.flow.publish(stack.owner, publication_id)
    await stack.pump()

    view = await stack.service.get(stack.owner, publication_id)
    assert published.status.value == "publishing"
    assert view.status.value == "completed"
    assert view.targets[0].status.value == "published"
    assert view.targets[0].external_url is not None
    assert (view.targets[0].credits_reserved, view.targets[0].credits_charged) == (PRICE, PRICE)
    assert await stack.scalar("SELECT balance FROM credit_wallets WHERE user_id = :u", u=stack.owner) == FUNDS - PRICE
    assert await stack.scalar("SELECT reserved FROM credit_wallets WHERE user_id = :u", u=stack.owner) == 0
    assert (
        await stack.scalar("SELECT status FROM credit_reservations WHERE ref_id = :t", t=view.targets[0].id)
        == "committed"
    )
    assert len(stack.notifier.finished_summaries) == 1


async def test_an_interrupted_upload_resumes_from_the_stored_checkpoint(stack: Stack) -> None:
    class Killed(BaseException):
        pass

    publication_id = await stack.create()
    await stack.flow.publish(stack.owner, publication_id)
    stack.script.fail_next(Stage.UPLOAD, Killed())
    item = stack.dispatch.queue.pop(0)

    with pytest.raises(Killed):
        await stack.runner.run(item.user_id, item.publication_id, item.target_id)
    status = await stack.scalar("SELECT status FROM publication_targets WHERE id = :t", t=item.target_id)
    checkpoint = await stack.scalar(
        "SELECT state -> 'upload' ->> 'completed' FROM publication_targets WHERE id = :t", t=item.target_id
    )
    await stack.runner.run(item.user_id, item.publication_id, item.target_id)

    assert (status, checkpoint) == ("uploading", "false")
    assert await stack.scalar("SELECT status FROM publication_targets WHERE id = :t", t=item.target_id) == "published"
    assert stack.script.calls.count(Stage.PREPARE) == 1


async def test_an_ambiguous_post_is_reconciled_and_commits_once_found(stack: Stack) -> None:
    publication_id = await stack.create()
    await stack.flow.publish(stack.owner, publication_id)
    stack.script.fail_next(Stage.PUBLISH, ProviderCallError("timeout", transport=True))
    stack.script.status = StatusResult(PostState.PUBLISHED, "post-1", "https://fake-platform.example/post-1")

    await stack.pump()

    view = await stack.service.get(stack.owner, publication_id)
    assert view.targets[0].status.value == "published"
    assert view.targets[0].resolution is not None
    assert view.targets[0].resolution.value == "fetch_status"
    assert await stack.scalar("SELECT balance FROM credit_wallets WHERE user_id = :u", u=stack.owner) == FUNDS - PRICE
