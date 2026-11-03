from collections.abc import AsyncIterator, Iterable
from dataclasses import dataclass, field
from uuid import UUID

import pytest
from fakeredis.aioredis import FakeRedis
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.publishing import EPOCH, KEY_ONE, OTHER, USER, PublishingWorld, make_spec
from tests.fakes.resources import make_resources
from tests.fakes.settings import make_settings

from motionile.core.clock import FrozenClock
from motionile.core.config import ProvidersMode
from motionile.core.ids import new_id
from motionile.core.redis import RedisStore
from motionile.core.resources import Resources
from motionile.core.security.encryption import KeyRing
from motionile.core.security.rbac import Principal, PrincipalKind
from motionile.entrypoints import api
from motionile.entrypoints.test_support_publishing import (
    JobSeeder,
    SeededJobResponse,
    controls_for,
    job_seeder_for,
)
from motionile.modules.auth import enforce_csrf
from motionile.modules.auth.dependencies import current_principal
from motionile.modules.media import Aspect
from motionile.modules.publishing import CallRecord, FakeWorld, Platform, PublishingTestControls, Stage
from motionile.modules.publishing.domain import GLOBAL_PUBLISHING_FLAG
from motionile.modules.publishing.vault import CredentialVault
from motionile.scripts.export_openapi import render_openapi

BASE = "/v1/_test/publishing"
CREDENTIALS = "credentials"


@dataclass
class RecordingFlags:
    enabled: set[str] = field(default_factory=set[str])
    actors: list[UUID] = field(default_factory=list[UUID])

    async def enable(self, session: AsyncSession, actor_id: UUID, keys: Iterable[str]) -> None:
        del session
        self.actors.append(actor_id)
        self.enabled.update(keys)


@dataclass
class Harness:
    application: FastAPI
    resources: Resources
    world: PublishingWorld
    flags: RecordingFlags
    caller: list[Principal]
    seeded_jobs: list[tuple[UUID, list[Aspect], int]] = field(default_factory=list[tuple[UUID, list[Aspect], int]])

    def sign_in(self, user_id: UUID | None) -> None:
        self.caller[:] = [Principal(PrincipalKind.USER, user_id=user_id)]

    def client(self) -> AsyncClient:
        return AsyncClient(transport=ASGITransport(app=self.application), base_url="http://test")

    @property
    def fake_world(self) -> FakeWorld:
        return FakeWorld(self.resources.redis_store)


async def harness_for(providers_mode: ProvidersMode, *, stub: bool) -> AsyncIterator[Harness]:
    settings = make_settings(providers_mode=providers_mode)
    resources = make_resources(settings)
    await resources.redis.aclose()
    redis = FakeRedis()
    resources.redis = redis
    resources.redis_store = RedisStore(redis, resources.redis_store.keys)
    application = api.create_app(settings, resources=resources)
    caller: list[Principal] = [Principal(PrincipalKind.USER, user_id=USER)]
    world = PublishingWorld()
    for platform in (Platform.YOUTUBE, Platform.DEVTO):
        world.specs[platform.value] = make_spec(platform, enabled=False)
    flags = RecordingFlags()
    controls = PublishingTestControls(
        transaction=world.transaction,
        store_factory=world.store,
        vault=CredentialVault(KeyRing({1: KEY_ONE})),
        flags=flags,
        clock=FrozenClock(EPOCH),
    )
    harness = Harness(application, resources, world, flags, caller)

    async def principal() -> Principal:
        return caller[0]

    async def csrf_passes() -> None:
        return None

    def stub_seeder() -> JobSeeder:
        async def seed(user_id: UUID, aspects: list[Aspect], duration_seconds: int) -> SeededJobResponse:
            harness.seeded_jobs.append((user_id, aspects, duration_seconds))
            return SeededJobResponse(job_id=new_id(), render_id=new_id())

        return seed

    application.dependency_overrides[current_principal] = principal
    application.dependency_overrides[enforce_csrf] = csrf_passes
    if stub:
        application.dependency_overrides[controls_for] = lambda: controls
        application.dependency_overrides[job_seeder_for] = stub_seeder
    yield harness
    await resources.aclose()


@pytest.fixture
async def harness() -> AsyncIterator[Harness]:
    async for built in harness_for(ProvidersMode.FAKE, stub=True):
        yield built


@pytest.fixture
async def live_harness() -> AsyncIterator[Harness]:
    async for built in harness_for(ProvidersMode.LIVE, stub=False):
        yield built


async def seed_account(harness: Harness, **body: object) -> dict[str, object]:
    async with harness.client() as client:
        response = await client.post(f"{BASE}/accounts", json={"platform": "youtube"} | body)
    assert response.status_code == 201, response.text
    created: dict[str, object] = response.json()
    return created


async def test_enabling_platforms_turns_on_their_specs_and_every_flag_they_need(harness: Harness) -> None:
    async with harness.client() as client:
        response = await client.post(f"{BASE}/platforms", json={"platforms": ["youtube", "devto", "youtube"]})

    assert response.status_code == 200
    assert response.json() == {"platforms": ["devto", "youtube"]}
    assert all(spec.is_enabled and spec.version == 2 for spec in harness.world.specs.values())
    assert harness.flags.enabled == {GLOBAL_PUBLISHING_FLAG, "publishing.youtube", "publishing.devto"}
    assert harness.flags.actors == [USER]


async def test_enabling_platforms_can_set_the_rate_limits(harness: Harness) -> None:
    async with harness.client() as client:
        response = await client.post(
            f"{BASE}/platforms",
            json={"platforms": ["devto"], "rateLimitPerHour": 7, "rateLimitPerDay": 70, "accountLimitPerDay": 3},
        )

    spec = harness.world.specs["devto"]
    assert response.status_code == 200
    assert (spec.rate_limit_per_hour, spec.rate_limit_per_day, spec.account_limit_per_day) == (7, 70, 3)
    assert harness.world.specs["youtube"].is_enabled is False


async def test_enabling_a_platform_without_a_seeded_spec_is_not_found(harness: Harness) -> None:
    async with harness.client() as client:
        response = await client.post(f"{BASE}/platforms", json={"platforms": ["x"]})

    assert response.status_code == 404
    assert response.json()["code"] == "platform_spec_not_found"
    assert harness.flags.enabled == set()


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"platforms": []},
        {"platforms": ["myspace"]},
        {"platforms": ["devto"], "rateLimitPerHour": 0},
        {"platforms": ["devto"], "userId": str(OTHER)},
    ],
)
async def test_invalid_enable_requests_are_rejected(harness: Harness, body: dict[str, object]) -> None:
    async with harness.client() as client:
        response = await client.post(f"{BASE}/platforms", json=body)

    assert response.status_code == 422
    assert all(not spec.is_enabled for spec in harness.world.specs.values())


async def test_a_seeded_account_belongs_to_the_caller_holds_sealed_credentials_and_lists_its_markers(
    harness: Harness,
) -> None:
    created = await seed_account(
        harness, handle="@seeded", displayName="Seeded", externalAccountId="chan-1", providerUserId="meta-user-7"
    )

    account_id = UUID(str(created["id"]))
    account = harness.world.accounts[account_id]
    assert account.user_id == USER
    assert (account.platform, account.status, account.handle) == ("youtube", "active", "@seeded")
    assert account.scopes
    assert account.provider_user_id == "meta-user-7"
    assert created["credentialMarkers"] == ["fake-access-seeded-chan-1", "fake-refresh-seeded-chan-1"]
    assert b"fake-access-seeded" not in harness.world.credentials[account_id].ciphertext


@pytest.mark.parametrize("platform", ["devto", "hashnode", "wordpress", "ghost"])
async def test_an_api_key_platform_account_is_seeded_without_oauth_scopes(harness: Harness, platform: str) -> None:
    created = await seed_account(harness, platform=platform)

    account = harness.world.accounts[UUID(str(created["id"]))]
    assert (account.platform, account.status, account.scopes) == (platform, "active", [])


async def test_seeding_the_same_account_again_updates_it_instead_of_adding_another(harness: Harness) -> None:
    first = await seed_account(harness, externalAccountId="chan-1")
    second = await seed_account(harness, externalAccountId="chan-1", status="expired")

    assert first["id"] == second["id"]
    assert len(harness.world.accounts) == 1
    assert second["status"] == "expired"


async def test_a_seeded_account_without_an_external_id_gets_a_generated_one(harness: Harness) -> None:
    first = await seed_account(harness)
    second = await seed_account(harness)

    assert first["externalAccountId"] != second["externalAccountId"]


async def test_credentials_are_reported_stored_until_they_are_deleted(harness: Harness) -> None:
    created = await seed_account(harness)
    path = f"{BASE}/accounts/{created['id']}/{CREDENTIALS}"
    async with harness.client() as client:
        before = await client.get(path)
        harness.world.credentials.pop(UUID(str(created["id"])))
        after = await client.get(path)

    assert before.json() == {"stored": True}
    assert after.json() == {"stored": False}


async def test_credentials_of_another_users_account_are_not_found(harness: Harness) -> None:
    created = await seed_account(harness)
    harness.sign_in(OTHER)
    async with harness.client() as client:
        response = await client.get(f"{BASE}/accounts/{created['id']}/{CREDENTIALS}")

    assert response.status_code == 404
    assert response.json()["code"] == "account_not_found"


async def test_queued_failures_report_how_many_are_pending_and_are_consumed_by_the_world(harness: Harness) -> None:
    account_id = new_id()
    async with harness.client() as client:
        response = await client.post(
            f"{BASE}/script/youtube/failures",
            json={
                "accountId": str(account_id),
                "stage": "publish",
                "kind": "rate_limited",
                "count": 3,
                "retryAfterSeconds": 12,
            },
        )

    assert response.status_code == 201
    assert response.json() == {"pending": 3}
    taken = await harness.fake_world.take_failure(Platform.YOUTUBE, account_id, Stage.PUBLISH)
    assert taken is not None
    assert (taken.kind.value, taken.retry_after_seconds) == ("rate_limited", 12)
    assert await harness.fake_world.pending_failures(Platform.YOUTUBE, account_id, Stage.PUBLISH) == 2


@pytest.mark.parametrize(
    "body",
    [
        {"stage": "publish"},
        {"stage": "publish", "kind": "explode"},
        {"stage": "teleport", "kind": "auth"},
        {"stage": "publish", "kind": "auth", "count": 0},
        {"stage": "publish", "kind": "auth", "count": 101},
        {"stage": "publish", "kind": "auth", "retryAfterSeconds": 0},
        {"stage": "publish", "kind": "auth", "extra": True},
    ],
)
async def test_invalid_failure_scripts_are_rejected(harness: Harness, body: dict[str, object]) -> None:
    async with harness.client() as client:
        response = await client.post(f"{BASE}/script/youtube/failures", json=body)

    assert response.status_code == 422


async def test_a_scripted_status_limits_and_identities_are_stored_for_the_fake_provider(harness: Harness) -> None:
    account_id = new_id()
    async with harness.client() as client:
        status = await client.put(
            f"{BASE}/script/devto/status",
            json={
                "accountId": str(account_id),
                "state": "published",
                "externalPostId": "post-9",
                "externalUrl": "https://dev.to/a/9",
            },
        )
        limits = await client.put(
            f"{BASE}/script/devto/limits",
            json={
                "accountId": str(account_id),
                "remainingPosts": 0,
                "privacyOptions": ["SELF_ONLY"],
                "details": {"creatorNickname": "Motionile", "creatorPrivacyOptions": ["SELF_ONLY"]},
            },
        )
        identities = await client.put(
            f"{BASE}/script/devto/identities",
            json={"identities": [{"externalId": "page-1", "handle": "@page"}]},
        )

    assert (status.status_code, limits.status_code, identities.status_code) == (204, 204, 204)
    scripted_status = await harness.fake_world.status_for(Platform.DEVTO, account_id)
    scripted_limits = await harness.fake_world.limits_for(Platform.DEVTO, account_id)
    scripted_identities = await harness.fake_world.identities_for(Platform.DEVTO)
    assert scripted_status is not None
    assert (scripted_status.state.value, scripted_status.external_url) == ("published", "https://dev.to/a/9")
    assert scripted_limits is not None
    assert (scripted_limits.remaining_posts, scripted_limits.privacy_options) == (0, ["SELF_ONLY"])
    assert scripted_limits.details == {"creatorNickname": "Motionile", "creatorPrivacyOptions": ["SELF_ONLY"]}
    assert [item.external_id for item in scripted_identities] == ["page-1"]


async def test_recorded_calls_are_read_back_per_platform_and_account(harness: Harness) -> None:
    account_id = new_id()
    await harness.fake_world.record(
        CallRecord(stage=Stage.PUBLISH, platform=Platform.X, account_id=account_id, at=EPOCH, caption="Hello")
    )
    async with harness.client() as client:
        match = await client.get(f"{BASE}/calls", params={"platform": "x", "accountId": str(account_id)})
        empty = await client.get(f"{BASE}/calls", params={"platform": "x"})

    assert [(call["stage"], call["caption"]) for call in match.json()["calls"]] == [("publish", "Hello")]
    assert empty.json() == {"calls": []}


async def test_seeding_a_job_runs_for_the_caller_with_bounded_options(harness: Harness) -> None:
    async with harness.client() as client:
        response = await client.post(f"{BASE}/jobs", json={"aspects": ["16:9", "9:16"], "durationSeconds": 30})
        defaults = await client.post(f"{BASE}/jobs", json={})
        too_long = await client.post(f"{BASE}/jobs", json={"durationSeconds": 500})
        no_aspects = await client.post(f"{BASE}/jobs", json={"aspects": []})

    assert response.status_code == 201
    assert set(response.json()) == {"jobId", "renderId"}
    assert defaults.status_code == 201
    assert harness.seeded_jobs == [
        (USER, [Aspect.LANDSCAPE, Aspect.PORTRAIT], 30),
        (USER, [Aspect.LANDSCAPE], 20),
    ]
    assert (too_long.status_code, no_aspects.status_code) == (422, 422)


async def test_a_principal_without_a_user_is_rejected_everywhere(harness: Harness) -> None:
    harness.sign_in(None)
    async with harness.client() as client:
        responses = [
            await client.post(f"{BASE}/platforms", json={"platforms": ["devto"]}),
            await client.post(f"{BASE}/accounts", json={"platform": "devto"}),
            await client.post(f"{BASE}/jobs", json={}),
            await client.get(f"{BASE}/calls", params={"platform": "x"}),
        ]

    assert [response.status_code for response in responses] == [401, 401, 401, 401]
    assert harness.flags.enabled == set()
    assert harness.seeded_jobs == []


async def test_every_route_answers_not_found_when_providers_are_live(live_harness: Harness) -> None:
    account = new_id()
    async with live_harness.client() as client:
        responses = [
            await client.post(f"{BASE}/platforms", json={"platforms": ["devto"]}),
            await client.post(f"{BASE}/accounts", json={"platform": "devto"}),
            await client.get(f"{BASE}/accounts/{account}/{CREDENTIALS}"),
            await client.post(f"{BASE}/jobs", json={}),
            await client.post(f"{BASE}/script/devto/failures", json={"stage": "publish", "kind": "auth"}),
            await client.put(f"{BASE}/script/devto/status", json={"state": "not_found"}),
            await client.put(f"{BASE}/script/devto/limits", json={}),
            await client.put(f"{BASE}/script/devto/identities", json={"identities": []}),
            await client.get(f"{BASE}/calls", params={"platform": "x"}),
        ]

    assert [response.status_code for response in responses] == [404] * len(responses)
    assert live_harness.flags.enabled == set()
    assert live_harness.seeded_jobs == []


def test_the_routes_are_absent_from_the_published_contract() -> None:
    contract = render_openapi()

    assert "/_test/publishing" not in contract
    assert "script/{platform}" not in contract


async def test_requests_without_credentials_never_reach_the_controls() -> None:
    settings = make_settings()
    resources = make_resources(settings)
    application = api.create_app(settings, resources=resources)
    async with AsyncClient(transport=ASGITransport(app=application), base_url="http://test") as client:
        response = await client.post(f"{BASE}/platforms", json={"platforms": ["devto"]})
    await resources.aclose()

    assert response.status_code in {401, 403}
