from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Annotated, Final
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import Field, JsonValue

from motionile.core.errors import problem_responses
from motionile.core.ids import new_id
from motionile.core.resources import Resources
from motionile.core.schemas import ResponseModel, StrictModel
from motionile.engine.ai.job_options import JobOptions
from motionile.entrypoints.test_support_knowledge import CallerDep, FakeResourcesDep
from motionile.modules.auth import enforce_csrf
from motionile.modules.generation import Job
from motionile.modules.media import Aspect, Asset, Render, Rendition, poster_key, render_media_prefix, rendition_key
from motionile.modules.publishing import (
    AccountStatus,
    CallRecord,
    CreatedAccount,
    FailureKind,
    FailureScript,
    FakeWorld,
    IdentityScript,
    LimitsScript,
    Platform,
    PostState,
    PublishingTestControls,
    SeededAccount,
    SpecOverrides,
    Stage,
    StatusScript,
    publishing_test_controls_for,
)
from motionile.modules.publishing import fake_world_for as world_factory

MAX_FAILURES_PER_CALL: Final = 100
MAX_IDENTITIES: Final = 10
SEEDED_DURATION_SECONDS: Final = 20
MILLISECONDS: Final = 1_000
SEEDED_VIDEO: Final = bytes(range(256)) * 4
SEEDED_STYLE: Final = "default"
SEEDED_LANGUAGE: Final = "en"
SEEDED_QUERY: Final = "How does a hash map handle collisions?"
DIMENSIONS: Final = {Aspect.LANDSCAPE: (1920, 1080), Aspect.PORTRAIT: (1080, 1920), Aspect.SQUARE: (1080, 1080)}


class EnablePlatformsRequest(StrictModel):
    platforms: list[Platform] = Field(min_length=1, max_length=len(Platform))
    rate_limit_per_hour: int | None = Field(default=None, ge=1, le=100_000)
    rate_limit_per_day: int | None = Field(default=None, ge=1, le=1_000_000)
    account_limit_per_day: int | None = Field(default=None, ge=1, le=100_000)


class EnabledPlatformsResponse(ResponseModel):
    platforms: list[Platform]


class SeedAccountRequest(StrictModel):
    platform: Platform
    external_account_id: str | None = Field(default=None, min_length=1, max_length=120)
    handle: str | None = Field(default=None, min_length=1, max_length=100)
    display_name: str | None = Field(default=None, min_length=1, max_length=80)
    status: AccountStatus = AccountStatus.ACTIVE
    provider_user_id: str | None = Field(default=None, min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class SeededAccountResponse(ResponseModel):
    id: UUID
    platform: Platform
    external_account_id: str
    handle: str | None
    status: AccountStatus
    credential_markers: list[str]


class CredentialsStoredResponse(ResponseModel):
    stored: bool


class SeedJobRequest(StrictModel):
    aspects: list[Aspect] = Field(default_factory=lambda: [Aspect.LANDSCAPE], min_length=1, max_length=3)
    duration_seconds: int = Field(default=SEEDED_DURATION_SECONDS, ge=5, le=120)


class SeededJobResponse(ResponseModel):
    job_id: UUID
    render_id: UUID


class QueueFailuresRequest(StrictModel):
    account_id: UUID | None = None
    stage: Stage
    kind: FailureKind
    count: int = Field(default=1, ge=1, le=MAX_FAILURES_PER_CALL)
    retry_after_seconds: int | None = Field(default=None, ge=1, le=86_400)
    message: str | None = Field(default=None, min_length=1, max_length=200)


class QueuedFailuresResponse(ResponseModel):
    pending: int


class ScriptStatusRequest(StrictModel):
    account_id: UUID | None = None
    state: PostState
    external_post_id: str | None = Field(default=None, min_length=1, max_length=200)
    external_url: str | None = Field(default=None, min_length=1, max_length=2_048)
    detail: str | None = Field(default=None, min_length=1, max_length=200)


class ScriptLimitsRequest(StrictModel):
    account_id: UUID | None = None
    max_duration_ms: int | None = Field(default=None, ge=1)
    max_size_bytes: int | None = Field(default=None, ge=1)
    remaining_posts: int | None = Field(default=None, ge=0)
    privacy_options: list[str] = Field(default_factory=list[str], max_length=10)
    details: dict[str, JsonValue] = Field(default_factory=dict[str, JsonValue], max_length=20)


class ScriptIdentitiesRequest(StrictModel):
    identities: list[IdentityScript] = Field(max_length=MAX_IDENTITIES)


class CallsResponse(ResponseModel):
    calls: list[CallRecord]


def controls_for(resources: FakeResourcesDep) -> PublishingTestControls:
    return publishing_test_controls_for(resources)


def world_for(resources: FakeResourcesDep) -> FakeWorld:
    return world_factory(resources)


type JobSeeder = Callable[[UUID, list[Aspect], int], Awaitable[SeededJobResponse]]


def job_seeder_for(resources: FakeResourcesDep) -> JobSeeder:
    async def seed(user_id: UUID, aspects: list[Aspect], duration_seconds: int) -> SeededJobResponse:
        return await seed_completed_job(resources, user_id, aspects, duration_seconds)

    return seed


JobSeederDep = Annotated[JobSeeder, Depends(job_seeder_for)]
ControlsDep = Annotated[PublishingTestControls, Depends(controls_for)]
WorldDep = Annotated[FakeWorld, Depends(world_for)]

publishing_test_router = APIRouter(prefix="/publishing", tags=["test_support"], dependencies=[Depends(enforce_csrf)])
RESPONSES = problem_responses(status.HTTP_401_UNAUTHORIZED, status.HTTP_404_NOT_FOUND)


@publishing_test_router.post(
    "/platforms",
    response_model=EnabledPlatformsResponse,
    status_code=status.HTTP_200_OK,
    summary="Enable the specs and the feature flags of the chosen platforms and optionally set their rate limits",
    responses=RESPONSES,
)
async def enable_platforms(
    body: EnablePlatformsRequest, user_id: CallerDep, controls: ControlsDep
) -> EnabledPlatformsResponse:
    overrides = SpecOverrides(body.rate_limit_per_hour, body.rate_limit_per_day, body.account_limit_per_day)
    return EnabledPlatformsResponse(platforms=await controls.enable_platforms(user_id, body.platforms, overrides))


@publishing_test_router.post(
    "/accounts",
    response_model=SeededAccountResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a connected account with stored fake credentials for the caller without any OAuth round trip",
    responses=RESPONSES,
)
async def seed_account(body: SeedAccountRequest, user_id: CallerDep, controls: ControlsDep) -> SeededAccountResponse:
    external_id = body.external_account_id or f"seeded-{new_id().hex[:12]}"
    created = await controls.seed_account(
        user_id,
        SeededAccount(body.platform, external_id, body.handle, body.display_name, body.status, body.provider_user_id),
    )
    return account_response(created)


def account_response(created: CreatedAccount) -> SeededAccountResponse:
    return SeededAccountResponse(
        id=created.id,
        platform=created.platform,
        external_account_id=created.external_account_id,
        handle=created.handle,
        status=created.status,
        credential_markers=list(created.credential_markers),
    )


@publishing_test_router.get(
    "/accounts/{account_id}/credentials",
    response_model=CredentialsStoredResponse,
    status_code=status.HTTP_200_OK,
    summary="Tell whether encrypted credentials are still stored for one of the caller's accounts",
    responses=problem_responses(status.HTTP_401_UNAUTHORIZED, status.HTTP_404_NOT_FOUND),
)
async def read_credentials_stored(
    account_id: UUID, user_id: CallerDep, controls: ControlsDep
) -> CredentialsStoredResponse:
    return CredentialsStoredResponse(stored=await controls.credentials_stored(user_id, account_id))


async def seed_completed_job(
    resources: Resources, user_id: UUID, aspects: list[Aspect], duration_seconds: int
) -> SeededJobResponse:
    job_id, render_id = new_id(), new_id()
    now = resources.clock.now()
    prefix = render_media_prefix(user_id, render_id)
    options = JobOptions(
        duration_seconds=duration_seconds,
        aspects=[aspect.value for aspect in aspects],
        style=SEEDED_STYLE,
        voice_id=new_id(),
        language=SEEDED_LANGUAGE,
    )
    async with resources.database.transaction() as session:
        composition = seeded_asset(user_id, f"{prefix}composition.html", "html", "text/plain")
        session.add(composition)
        await session.flush()
        session.add(
            Render(
                id=render_id,
                owner_user_id=user_id,
                source="job",
                status="completed",
                progress=100,
                options={},
                composition_asset_id=composition.id,
                duration_ms=duration_seconds * MILLISECONDS,
                started_at=now,
                completed_at=now,
            )
        )
        await session.flush()
        for aspect in aspects:
            width, height = DIMENSIONS[aspect]
            key = rendition_key(user_id, render_id, aspect)
            video = seeded_asset(user_id, key, "video", "video/mp4")
            poster = seeded_asset(user_id, poster_key(user_id, render_id, aspect, "jpg"), "thumbnail", "image/jpeg")
            session.add_all([video, poster])
            await session.flush()
            session.add(
                Rendition(
                    id=new_id(),
                    render_id=render_id,
                    aspect=aspect.value,
                    width=width,
                    height=height,
                    asset_id=video.id,
                    poster_jpeg_asset_id=poster.id,
                    status="ready",
                    duration_ms=duration_seconds * MILLISECONDS,
                )
            )
        session.add(
            Job(
                id=job_id,
                user_id=user_id,
                source="query",
                query=SEEDED_QUERY,
                options=options.model_dump(mode="json", by_alias=True),
                status="completed",
                started_at=now,
                completed_at=now,
                render_id=render_id,
            )
        )
        await session.flush()
    for aspect in aspects:
        await resources.storage.put(
            rendition_key(user_id, render_id, aspect), single_chunk(SEEDED_VIDEO), content_type="video/mp4"
        )
        await resources.storage.put(
            poster_key(user_id, render_id, aspect, "jpg"), single_chunk(SEEDED_VIDEO), content_type="image/jpeg"
        )
    return SeededJobResponse(job_id=job_id, render_id=render_id)


@publishing_test_router.post(
    "/jobs",
    response_model=SeededJobResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Insert a completed job with a finished render and one stored rendition per aspect for the caller",
    responses=RESPONSES,
)
async def seed_job(body: SeedJobRequest, user_id: CallerDep, seed: JobSeederDep) -> SeededJobResponse:
    return await seed(user_id, body.aspects, body.duration_seconds)


async def single_chunk(data: bytes) -> AsyncIterator[bytes]:
    yield data


def seeded_asset(owner: UUID, key: str, kind: str, content_type: str) -> Asset:
    return Asset(
        id=new_id(),
        owner_user_id=owner,
        kind=kind,
        storage_key=key,
        content_type=content_type,
        size_bytes=len(SEEDED_VIDEO),
        sha256=bytes(32),
        status="ready",
        metadata_={},
    )


@publishing_test_router.post(
    "/script/{platform}/failures",
    response_model=QueuedFailuresResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Queue scripted failures for one stage of the fake provider of a platform, optionally for one account",
    responses=RESPONSES,
)
async def queue_failures(
    platform: Platform, body: QueueFailuresRequest, user_id: CallerDep, world: WorldDep
) -> QueuedFailuresResponse:
    del user_id
    failure = FailureScript(kind=body.kind, retry_after_seconds=body.retry_after_seconds, message=body.message)
    await world.push_failures(platform, body.account_id, body.stage, failure, body.count)
    return QueuedFailuresResponse(pending=await world.pending_failures(platform, body.account_id, body.stage))


@publishing_test_router.put(
    "/script/{platform}/status",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Script what the fake provider answers when the engine looks a post up after an uncertain outcome",
    responses=RESPONSES,
)
async def script_status(platform: Platform, body: ScriptStatusRequest, user_id: CallerDep, world: WorldDep) -> None:
    del user_id
    await world.put_status(
        platform,
        body.account_id,
        StatusScript(
            state=body.state,
            external_post_id=body.external_post_id,
            external_url=body.external_url,
            detail=body.detail,
        ),
    )


@publishing_test_router.put(
    "/script/{platform}/limits",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Script the live limits the fake provider reports for a platform or one account",
    responses=RESPONSES,
)
async def script_limits(platform: Platform, body: ScriptLimitsRequest, user_id: CallerDep, world: WorldDep) -> None:
    del user_id
    await world.put_limits(
        platform,
        body.account_id,
        LimitsScript(
            max_duration_ms=body.max_duration_ms,
            max_size_bytes=body.max_size_bytes,
            remaining_posts=body.remaining_posts,
            privacy_options=body.privacy_options,
            details=body.details,
        ),
    )


@publishing_test_router.put(
    "/script/{platform}/identities",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Script the accounts the fake provider returns when a user connects the platform",
    responses=RESPONSES,
)
async def script_identities(
    platform: Platform, body: ScriptIdentitiesRequest, user_id: CallerDep, world: WorldDep
) -> None:
    del user_id
    await world.put_identities(platform, body.identities)


@publishing_test_router.get(
    "/calls",
    response_model=CallsResponse,
    status_code=status.HTTP_200_OK,
    summary="Read the calls the fake provider of a platform recorded for one account, or for connecting",
    responses=RESPONSES,
)
async def read_calls(
    platform: Annotated[Platform, Query()],
    user_id: CallerDep,
    world: WorldDep,
    account_id: Annotated[UUID | None, Query(alias="accountId")] = None,
) -> CallsResponse:
    del user_id
    return CallsResponse(calls=await world.calls(platform, account_id))
