import hashlib
from collections.abc import AsyncIterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import text
from tests.fakes.platforms import articles, sites
from tests.fakes.platforms.cdn import SignedMedia
from tests.fakes.platforms.world import GHOST_HOST, WORDPRESS_HOST, PlatformWorld
from tests.fakes.publications import (
    JOB_DURATION_MS,
    BytesStream,
    Dispatched,
    FakeJobs,
    FakeMedia,
    FakeNotifier,
    FakeShares,
    RecordingDispatch,
    RecordingFeed,
    StaticPricing,
    StaticPublicationRuntime,
)

from motionile.core.clock import FrozenClock
from motionile.core.db import Database
from motionile.core.ids import new_id
from motionile.core.resources import Resources
from motionile.modules.credits import CreditsService, GrantCommand
from motionile.modules.media import (
    Aspect,
    Asset,
    Render,
    Rendition,
    RenditionFile,
    poster_key,
    render_media_prefix,
    rendition_key,
)
from motionile.modules.publishing import accounts_service_for, vault_for
from motionile.modules.publishing.conclusion import Concluder
from motionile.modules.publishing.domain import GLOBAL_PUBLISHING_FLAG, ConnectionKind, Platform
from motionile.modules.publishing.ports import MediaBundle, PublishableJob, PublishMedia
from motionile.modules.publishing.providers import MediaSource, TokenSet, provider_registry
from motionile.modules.publishing.publication_repository import SqlPublicationRepository
from motionile.modules.publishing.publication_schemas import (
    PublicationCreateRequest,
    PublicationView,
    TargetInput,
    TargetView,
)
from motionile.modules.publishing.publication_service import PublicationsService
from motionile.modules.publishing.publication_support import PublicationDeps
from motionile.modules.publishing.publish_flow import PublishFlow
from motionile.modules.publishing.reconciler import Reconciler
from motionile.modules.publishing.runtime import PlatformFlagGate
from motionile.modules.publishing.scheduler import Dispatcher
from motionile.modules.publishing.schemas import AccountView
from motionile.modules.publishing.scopes import PAGES_VARIANT
from motionile.modules.publishing.service import AccountsService
from motionile.modules.publishing.spec_model import load_spec_directory
from motionile.modules.publishing.spec_service import SpecSeeder
from motionile.modules.publishing.target_credits import TargetCredits
from motionile.modules.publishing.target_runner import RunnerDeps, TargetRunner
from motionile.modules.publishing.throttle import RedisThrottle
from motionile.modules.publishing.vault import SealedCredentials

SEEDS = Path(__file__).resolve().parents[3] / "seeds" / "platform_specs"
VIDEO_SIZE = 30_500_000
FUNDS = 1_000
PLATFORM_PRICE = 3
POSTER = b"\xff\xd8\xff" + bytes(2_000)
SUBTITLES = b"1\n00:00:00,000 --> 00:00:02,000\nHello\n"
JOB_TITLE = "How does TCP work?"
MASTER_CAPTION = "A short tour of the TCP handshake"
ARTICLE_MARKDOWN = "## Handshake\n\nSYN, SYN-ACK, ACK.\n"
ARTICLE_HTML = "<h2>Handshake</h2><p>SYN, SYN-ACK, ACK.</p>"
PERSISTED_AT = datetime(2026, 10, 19, 12, 0, tzinfo=UTC)
MEDIA_ROWS = ("DELETE FROM renditions", "DELETE FROM renders", "DELETE FROM assets")
PUBLISHING_TABLES = (
    "publication_targets, publications, account_credentials, connected_accounts, platform_specs, usage_records, "
    "credit_ledger, credit_reservations, credit_lots, credit_wallets"
)
KEY_CREDENTIALS: dict[Platform, dict[str, str]] = {
    Platform.DEVTO: {"api_key": articles.DEVTO_KEY},
    Platform.HASHNODE: {"api_key": articles.HASHNODE_TOKEN},
    Platform.WORDPRESS: {
        "site_url": f"https://{WORDPRESS_HOST}",
        "username": sites.WORDPRESS_USER,
        "application_password": sites.WORDPRESS_PASSWORD,
    },
    Platform.GHOST: {"site_url": f"https://{GHOST_HOST}", "admin_api_key": sites.GHOST_KEY},
}


PORTRAIT_DEFAULTS: dict[str, Any] = {"aspect": Aspect.PORTRAIT, "title": None, "hashtags": ["tcp"]}
ARTICLE_DEFAULTS: dict[str, Any] = {
    "aspect": Aspect.LANDSCAPE,
    "caption": "A short tour of TCP",
    "hashtags": ["tcp", "networking"],
    "settings": {"status": "published"},
    "article": {"markdown": ARTICLE_MARKDOWN, "html": ARTICLE_HTML, "summary": "A short tour of TCP"},
}
PLATFORM_DEFAULTS: dict[Platform, dict[str, Any]] = {
    Platform.YOUTUBE: {
        "aspect": Aspect.LANDSCAPE,
        "hashtags": ["tcp"],
        "settings": {"privacy_status": "private", "made_for_kids": False, "category_id": "27"},
    },
    Platform.LINKEDIN: {
        "aspect": Aspect.LANDSCAPE,
        "hashtags": ["networking"],
        "settings": {"visibility": "PUBLIC"},
    },
    Platform.INSTAGRAM: PORTRAIT_DEFAULTS,
    Platform.FACEBOOK: PORTRAIT_DEFAULTS,
    Platform.THREADS: PORTRAIT_DEFAULTS,
    Platform.X: {"aspect": Aspect.LANDSCAPE, "title": None, "hashtags": ["tcp"]},
    Platform.TIKTOK: {
        "aspect": Aspect.PORTRAIT,
        "title": None,
        "settings": {
            "privacy_level": "SELF_ONLY",
            "disable_comment": False,
            "disable_duet": False,
            "disable_stitch": False,
            "brand_content_toggle": False,
            "brand_organic_toggle": False,
        },
    },
}


def digest(data: bytes | bytearray) -> str:
    return hashlib.sha256(data).hexdigest()


class VideoAsset:
    def __init__(self, size: int) -> None:
        self.size = size
        self.data = (bytes(range(251)) * (size // 251 + 1))[:size]
        self.sha256 = hashlib.sha256(self.data).hexdigest()


class AssetStream:
    def __init__(self, data: bytes, piece: int = 1 << 20) -> None:
        self.data = data
        self.piece = piece
        self.offsets: list[int] = []

    async def open(self, offset: int = 0) -> AsyncIterator[bytes]:
        self.offsets.append(offset)
        for start in range(offset, len(self.data), self.piece):
            yield self.data[start : start + self.piece]


class SizedMedia(FakeMedia):
    def __init__(self, cdn: SignedMedia, size: int = VIDEO_SIZE) -> None:
        super().__init__()
        self.cdn = cdn
        self.asset = VideoAsset(size)
        self.streams: list[AssetStream] = []
        self.rendition_ids: dict[tuple[UUID, Aspect], UUID] = {}

    def file(self, render_id: UUID, aspect: Aspect, *, duration_ms: int = JOB_DURATION_MS) -> RenditionFile:
        identifier = self.rendition_ids.setdefault((render_id, aspect), new_id())
        return replace(
            super().file(render_id, aspect, duration_ms=duration_ms),
            rendition_id=identifier,
            size_bytes=self.asset.size,
        )

    async def bundle(
        self, user_id: UUID, file: RenditionFile, *, pull_ttl: timedelta | None, with_video: bool
    ) -> MediaBundle:
        del user_id
        self.pull_ttls.append(pull_ttl)
        video = None
        if with_video:
            stream = AssetStream(self.asset.data)
            self.streams.append(stream)
            signed = None
            if pull_ttl is not None:
                self.cdn.put(file.storage_key, self.asset.data)
                signed = self.cdn.issue(file.storage_key, pull_ttl)
            video = MediaSource(
                content_type=file.content_type,
                size_bytes=file.size_bytes,
                stream=stream,
                signed_url=signed,
                duration_ms=file.duration_ms,
                width=file.width,
                height=file.height,
            )
        thumbnail = (
            MediaSource("image/jpeg", len(POSTER), stream=BytesStream(POSTER)) if file.poster_key is not None else None
        )
        return MediaBundle(video=video, thumbnail=thumbnail, subtitles=SUBTITLES if with_video else None)


@dataclass
class PublishingRig:
    resources: Resources
    clock: FrozenClock
    world: PlatformWorld
    owner: UUID
    job: PublishableJob
    media: SizedMedia
    jobs: FakeJobs
    shares: FakeShares
    notifier: FakeNotifier
    dispatch: RecordingDispatch
    feed: RecordingFeed
    runtime: StaticPublicationRuntime
    pricing: StaticPricing
    ledger: CreditsService
    accounts: AccountsService
    service: PublicationsService
    flow: PublishFlow
    runner: TargetRunner
    reconciler: Reconciler
    dispatcher: Dispatcher
    events: list[Any] = field(default_factory=list[Any])

    @property
    def database(self) -> Database:
        return self.resources.database

    async def scalar(self, statement: str, **values: object) -> Any:
        async with self.database.transaction() as session:
            return await session.scalar(text(statement), values)

    async def rows(self, statement: str, **values: object) -> list[dict[str, Any]]:
        async with self.database.transaction() as session:
            result = await session.execute(text(statement), values)
            return [dict(row) for row in result.mappings().all()]

    async def connect(self, platform: Platform, *, user_id: UUID | None = None, **options: Any) -> AccountView:
        if platform.kind is ConnectionKind.API_KEY:
            return await self.accounts.connect_with_key(user_id or self.owner, platform, KEY_CREDENTIALS[platform])
        return await self.connect_oauth(platform, user_id=user_id, **options)

    async def connect_oauth(  # noqa: PLR0913
        self,
        platform: Platform,
        *,
        user_id: UUID | None = None,
        variant: str = "default",
        subject: str | None = None,
        pick: str | None = None,
        granted: tuple[str, ...] | None = None,
    ) -> AccountView:
        owner = user_id or self.owner
        url = await self.accounts.start_oauth(owner, platform, variant)
        consent = self.world.authorize(platform, url, subject=subject, granted=granted, pages=variant == PAGES_VARIANT)
        outcome = await self.accounts.complete_oauth(owner, platform, consent.state, consent.code)
        if outcome.result == "selection":
            assert outcome.selection_id is not None
            selection = await self.accounts.read_selection(owner, outcome.selection_id)
            chosen = pick or selection.candidates[0].external_account_id
            created = await self.accounts.finish_selection(owner, outcome.selection_id, [chosen])
            return created[0]
        assert outcome.result == "connected", outcome
        listing = await self.accounts.list_accounts(owner, None, 50, include_disconnected=False)
        return next(item for item in reversed(listing.items) if item.platform is platform)

    def target(self, platform: Platform, account: AccountView, **overrides: Any) -> TargetInput:
        return build_target(platform, account.id, **overrides)

    async def create(self, targets: list[TargetInput], **options: Any) -> UUID:
        view = await self.service.create(
            self.owner,
            PublicationCreateRequest(job_id=self.job.id, master_caption=MASTER_CAPTION, targets=targets, **options),
        )
        return view.id

    async def publish(self, targets: list[TargetInput], **options: Any) -> UUID:
        publication_id = await self.create(targets, **options)
        await self.flow.publish(self.owner, publication_id)
        return publication_id

    async def view(self, publication_id: UUID) -> PublicationView:
        return await self.service.get(self.owner, publication_id)

    async def only_target(self, publication_id: UUID) -> TargetView:
        return (await self.view(publication_id)).targets[0]

    async def target_of(self, publication_id: UUID, platform: Platform) -> TargetView:
        view = await self.view(publication_id)
        return next(item for item in view.targets if item.platform is platform)

    async def pump(self, *, advance: bool = False, limit: int = 200) -> int:
        executed = 0
        for _ in range(limit):
            ready = [item for item in self.dispatch.queue if advance or not item.delay]
            if not ready:
                break
            item = min(ready, key=lambda entry: entry.delay or timedelta(0))
            self.dispatch.queue.remove(item)
            if item.delay:
                self.clock.advance(item.delay)
            await self.execute(item)
            executed += 1
        return executed

    async def execute(self, item: Dispatched) -> None:
        runner = self.runner.run if item.kind == "run" else self.reconciler.run
        await runner(item.user_id, item.publication_id, item.target_id)

    def first(self, kind: str) -> Dispatched:
        item = next(entry for entry in self.dispatch.queue if entry.kind == kind)
        self.dispatch.queue.remove(item)
        return item

    async def stored_tokens(self, account_id: UUID) -> TokenSet:
        rows = await self.rows(
            "SELECT ciphertext, nonce, key_version FROM account_credentials WHERE connected_account_id = :id",
            id=account_id,
        )
        row = rows[0]
        sealed = SealedCredentials(bytes(row["ciphertext"]), bytes(row["nonce"]), row["key_version"])
        return vault_for(self.resources).open(account_id, sealed)

    async def wallet(self) -> tuple[int, int]:
        async with self.database.transaction() as session:
            view = await self.ledger.wallet(session, self.owner)
        return view.balance, view.reserved

    async def reservation_statuses(self, publication_id: UUID) -> list[str]:
        rows = await self.rows(
            "SELECT r.status FROM credit_reservations r JOIN publication_targets t ON t.id = r.ref_id "
            "WHERE t.publication_id = :p ORDER BY t.created_at, t.id",
            p=publication_id,
        )
        return [row["status"] for row in rows]


def build_target(platform: Platform, account_id: UUID, **overrides: Any) -> TargetInput:
    values: dict[str, Any] = {"account_id": account_id, "title": JOB_TITLE, "caption": MASTER_CAPTION}
    values.update(defaults_for(platform))
    values.update(overrides)
    return TargetInput(**values)


def defaults_for(platform: Platform) -> dict[str, Any]:
    return dict(PLATFORM_DEFAULTS.get(platform, ARTICLE_DEFAULTS))


async def seed_platform_specs(database: Database) -> None:
    seeder = SpecSeeder(database.transaction, SqlPublicationRepository)
    await seeder.sync(load_spec_directory(SEEDS))
    keys = [GLOBAL_PUBLISHING_FLAG, *(platform.flag_key for platform in Platform)]
    async with database.transaction() as session:
        await session.execute(text("UPDATE platform_specs SET is_enabled = true"))
        for key in keys:
            await session.execute(
                text(
                    "INSERT INTO feature_flags (key, description, enabled, rollout_percentage, rules) VALUES "
                    "(:key, 'integration', true, 100, '[]'::jsonb) ON CONFLICT (key) DO UPDATE SET enabled = true, "
                    "rollout_percentage = 100"
                ),
                {"key": key},
            )


@dataclass
class FlagSnapshot:
    rows: list[dict[str, Any]]

    @classmethod
    async def take(cls, database: Database) -> "FlagSnapshot":
        async with database.transaction() as session:
            result = await session.execute(
                text(
                    "SELECT key, description, enabled, rollout_percentage, rules::text AS rules FROM feature_flags "
                    "WHERE key = 'publishing.enabled' OR key LIKE 'publishing.%'"
                )
            )
            return cls([dict(row) for row in result.mappings().all()])

    async def restore(self, database: Database) -> None:
        async with database.transaction() as session:
            await session.execute(text("DELETE FROM feature_flags WHERE key LIKE 'publishing.%'"))
            for row in self.rows:
                await session.execute(
                    text(
                        "INSERT INTO feature_flags (key, description, enabled, rollout_percentage, rules) VALUES "
                        "(:key, :description, :enabled, :rollout_percentage, CAST(:rules AS jsonb))"
                    ),
                    row,
                )


async def persist_renditions(database: Database, media: SizedMedia) -> None:
    async with database.transaction() as session:
        for render_id, render in media.renders.items():
            prefix = render_media_prefix(render.owner, render_id)
            composition = stored_asset(render.owner, f"{prefix}composition.html", "html", "text/plain")
            session.add(composition)
            await session.flush()
            session.add(
                Render(
                    id=render_id,
                    owner_user_id=render.owner,
                    source="job",
                    status="completed",
                    progress=100,
                    options={},
                    composition_asset_id=composition.id,
                    duration_ms=JOB_DURATION_MS,
                    started_at=PERSISTED_AT,
                    completed_at=PERSISTED_AT,
                )
            )
            await session.flush()
            for file in render.files:
                video = stored_asset(
                    render.owner, rendition_key(render.owner, render_id, file.aspect), "video", "video/mp4"
                )
                poster = stored_asset(
                    render.owner, poster_key(render.owner, render_id, file.aspect, "jpg"), "thumbnail", "image/jpeg"
                )
                session.add_all([video, poster])
                await session.flush()
                session.add(
                    Rendition(
                        id=file.rendition_id,
                        render_id=render_id,
                        aspect=file.aspect.value,
                        width=file.width,
                        height=file.height,
                        asset_id=video.id,
                        poster_jpeg_asset_id=poster.id,
                        status="ready",
                        duration_ms=file.duration_ms,
                    )
                )


def stored_asset(owner: UUID, key: str, kind: str, content_type: str) -> Asset:
    return Asset(
        id=new_id(),
        owner_user_id=owner,
        kind=kind,
        storage_key=key,
        content_type=content_type,
        size_bytes=VIDEO_SIZE,
        sha256=bytes(32),
        status="ready",
        metadata_={},
    )


async def purge_publishing_data(database: Database, user_ids: list[UUID]) -> None:
    async with database.transaction() as session:
        await session.execute(text("SET LOCAL motionile.allow_purge = 'on'"))
        await session.execute(text(f"TRUNCATE {PUBLISHING_TABLES}"))
        for statement in MEDIA_ROWS:
            await session.execute(text(statement))
        await session.execute(
            text(
                "DELETE FROM audit_log WHERE actor_user_id = ANY(:ids) OR action LIKE 'publishing.%' "
                "OR action LIKE 'auth.%'"
            ),
            {"ids": user_ids},
        )
        await session.execute(text("DELETE FROM jobs WHERE user_id = ANY(:ids)"), {"ids": user_ids})
        await session.execute(text("DELETE FROM user_roles WHERE user_id = ANY(:ids)"), {"ids": user_ids})
        await session.execute(text("DELETE FROM users WHERE id = ANY(:ids)"), {"ids": user_ids})


async def create_owner_with_job(database: Database) -> tuple[UUID, UUID]:
    owner = new_id()
    job_id = new_id()
    async with database.transaction() as session:
        await session.execute(text("INSERT INTO users (id) VALUES (:id)"), {"id": owner})
        await session.execute(
            text(
                "INSERT INTO jobs (id, user_id, source, query, status, completed_at) VALUES "
                "(:id, :user, 'query', :query, 'completed', now())"
            ),
            {"id": job_id, "user": owner, "query": JOB_TITLE},
        )
    return owner, job_id


async def build_rig(
    resources: Resources, clock: FrozenClock, world: PlatformWorld, *, media_override: PublishMedia | None = None
) -> PublishingRig:
    database = resources.database
    await seed_platform_specs(database)
    owner, job_id = await create_owner_with_job(database)
    ledger = CreditsService(clock, resources.settings.billing)
    async with database.transaction() as session:
        await ledger.grant(session, GrantCommand(owner, FUNDS, "promo", f"fund:{owner}"))
    media = SizedMedia(world.cdn)
    render_id = media.add_render(owner, (Aspect.LANDSCAPE, Aspect.PORTRAIT))
    await persist_renditions(database, media)
    job = PublishableJob(job_id, render_id, JOB_TITLE, JOB_DURATION_MS, (Aspect.LANDSCAPE, Aspect.PORTRAIT))
    jobs = FakeJobs()
    jobs.add(owner, job)
    runtime = StaticPublicationRuntime()
    for platform in Platform:
        runtime.credits[platform] = PLATFORM_PRICE
    accounts = accounts_service_for(resources, provider_registry)
    dispatch = RecordingDispatch()
    feed = RecordingFeed()
    notifier = FakeNotifier()
    pricing = StaticPricing()
    shares = FakeShares()
    deps = PublicationDeps(
        transaction=database.transaction,
        store_factory=SqlPublicationRepository,
        jobs=jobs,
        media=media_override or media,
        accounts=accounts,
        credits=TargetCredits(ledger, clock),
        runtime=runtime,
        gate=PlatformFlagGate(resources.redis_store),
        pricing=pricing,
        dispatch=dispatch,
        feed=feed,
        clock=clock,
    )
    runner_deps = RunnerDeps(base=deps, shares=shares, throttle=RedisThrottle(resources.redis_store), notifier=notifier)
    concluder = Concluder(SqlPublicationRepository, dispatch, feed, notifier, clock)
    service = PublicationsService(deps)
    flow = PublishFlow(deps, service)
    return PublishingRig(
        resources=resources,
        clock=clock,
        world=world,
        owner=owner,
        job=job,
        media=media,
        jobs=jobs,
        shares=shares,
        notifier=notifier,
        dispatch=dispatch,
        feed=feed,
        runtime=runtime,
        pricing=pricing,
        ledger=ledger,
        accounts=accounts,
        service=service,
        flow=flow,
        runner=TargetRunner(runner_deps, concluder),
        reconciler=Reconciler(runner_deps, concluder),
        dispatcher=Dispatcher(deps, flow),
    )
