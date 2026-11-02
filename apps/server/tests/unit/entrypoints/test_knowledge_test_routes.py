from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from tests.fakes.resources import make_resources
from tests.fakes.settings import make_settings

from motionile.core.config import ProvidersMode
from motionile.core.ids import new_id
from motionile.core.resources import Resources
from motionile.core.security.rbac import Principal, PrincipalKind
from motionile.entrypoints import api
from motionile.entrypoints.test_support_knowledge import (
    Retriever,
    RetrieveRequest,
    RetrieveResponse,
    Seeder,
    retriever_for,
    seeder_for,
)
from motionile.modules.auth import enforce_csrf
from motionile.modules.auth.dependencies import current_principal
from motionile.scripts.export_openapi import render_openapi

SEED_PATH = "/v1/_test/knowledge/seed"
RETRIEVE_PATH = "/v1/_test/knowledge/retrieve"


@dataclass
class Harness:
    application: FastAPI
    resources: Resources
    caller: list[Principal]
    seeds: list[tuple[UUID, int, int]] = field(default_factory=list[tuple[UUID, int, int]])
    retrievals: list[tuple[UUID, RetrieveRequest]] = field(default_factory=list[tuple[UUID, RetrieveRequest]])

    def sign_in(self, user_id: UUID | None) -> None:
        self.caller[:] = [Principal(PrincipalKind.USER, user_id=user_id)]

    def client(self) -> AsyncClient:
        return AsyncClient(transport=ASGITransport(app=self.application), base_url="http://test")


async def harness_for(providers_mode: ProvidersMode, *, stub: bool) -> AsyncIterator[Harness]:
    settings = make_settings(providers_mode=providers_mode)
    resources = make_resources(settings)
    application = api.create_app(settings, resources=resources)
    caller: list[Principal] = [Principal(PrincipalKind.USER, user_id=new_id())]
    harness = Harness(application, resources, caller)

    async def principal() -> Principal:
        return caller[0]

    async def csrf_passes() -> None:
        return None

    def stub_seeder() -> Seeder:
        async def seed(user_id: UUID, source_count: int, chunks_per_source: int) -> list[UUID]:
            harness.seeds.append((user_id, source_count, chunks_per_source))
            return [new_id() for _ in range(source_count)]

        return seed

    def stub_retriever() -> Retriever:
        async def retrieve(user_id: UUID, request: RetrieveRequest) -> RetrieveResponse:
            harness.retrievals.append((user_id, request))
            return RetrieveResponse(passage_count=3, elapsed_ms=1.5)

        return retrieve

    application.dependency_overrides[current_principal] = principal
    application.dependency_overrides[enforce_csrf] = csrf_passes
    if stub:
        application.dependency_overrides[seeder_for] = stub_seeder
        application.dependency_overrides[retriever_for] = stub_retriever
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


def caller_id(harness: Harness) -> UUID:
    user_id = harness.caller[0].user_id
    assert user_id is not None
    return user_id


async def test_seeding_runs_for_the_calling_user_and_reports_the_chunk_total(harness: Harness) -> None:
    async with harness.client() as client:
        response = await client.post(SEED_PATH, json={"sourceCount": 4, "chunksPerSource": 250})

    body = response.json()
    assert response.status_code == 201
    assert body["chunkCount"] == 1000
    assert len(body["sourceIds"]) == 4
    assert harness.seeds == [(caller_id(harness), 4, 250)]


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"sourceCount": 0, "chunksPerSource": 10},
        {"sourceCount": 11, "chunksPerSource": 10},
        {"sourceCount": 1, "chunksPerSource": 0},
        {"sourceCount": 1, "chunksPerSource": 1001},
        {"sourceCount": 1, "chunksPerSource": 10, "userId": "00000000-0000-0000-0000-000000000000"},
    ],
)
async def test_an_invalid_seed_request_is_rejected_before_anything_is_inserted(
    harness: Harness, body: dict[str, object]
) -> None:
    async with harness.client() as client:
        response = await client.post(SEED_PATH, json=body)

    assert response.status_code == 422
    assert harness.seeds == []


async def test_retrieval_runs_for_the_calling_user_and_returns_only_the_count_and_the_timing(
    harness: Harness,
) -> None:
    source_id = new_id()
    async with harness.client() as client:
        response = await client.post(RETRIEVE_PATH, json={"sourceIds": [str(source_id)], "query": "how do tides work"})

    assert response.status_code == 200
    assert response.json() == {"passageCount": 3, "elapsedMs": 1.5}
    user_id, request = harness.retrievals[0]
    assert user_id == caller_id(harness)
    assert request.source_ids == [source_id]
    assert request.top_k == 8


@pytest.mark.parametrize(
    "body",
    [
        {"query": "tides"},
        {"sourceIds": [], "query": "tides"},
        {"sourceIds": [str(UUID(int=1))] * 11, "query": "tides"},
        {"sourceIds": [str(UUID(int=1))], "query": ""},
        {"sourceIds": [str(UUID(int=1))], "query": "x" * 501},
        {"sourceIds": [str(UUID(int=1))], "query": "tides", "topK": 21},
        {"sourceIds": [str(UUID(int=1))], "query": "tides", "userId": str(UUID(int=2))},
    ],
)
async def test_an_invalid_retrieval_request_is_rejected(harness: Harness, body: dict[str, object]) -> None:
    async with harness.client() as client:
        response = await client.post(RETRIEVE_PATH, json=body)

    assert response.status_code == 422
    assert harness.retrievals == []


async def test_a_principal_without_a_user_is_rejected(harness: Harness) -> None:
    harness.sign_in(None)
    async with harness.client() as client:
        seeded = await client.post(SEED_PATH, json={"sourceCount": 1, "chunksPerSource": 1})
        retrieved = await client.post(RETRIEVE_PATH, json={"sourceIds": [str(new_id())], "query": "tides"})

    assert seeded.status_code == 401
    assert retrieved.status_code == 401
    assert harness.seeds == []
    assert harness.retrievals == []


async def test_the_routes_answer_not_found_when_providers_are_live(live_harness: Harness) -> None:
    async with live_harness.client() as client:
        seeded = await client.post(SEED_PATH, json={"sourceCount": 1, "chunksPerSource": 1})
        retrieved = await client.post(RETRIEVE_PATH, json={"sourceIds": [str(new_id())], "query": "tides"})

    assert seeded.status_code == 404
    assert retrieved.status_code == 404


def test_the_routes_are_absent_from_the_published_contract() -> None:
    contract = render_openapi()

    assert "/_test/knowledge" not in contract
    assert "knowledge/seed" not in contract


async def test_requests_without_credentials_never_reach_the_seeder() -> None:
    settings = make_settings()
    resources = make_resources(settings)
    application = api.create_app(settings, resources=resources)
    async with AsyncClient(transport=ASGITransport(app=application), base_url="http://test") as client:
        response = await client.post(SEED_PATH, json={"sourceCount": 1, "chunksPerSource": 1})
    await resources.aclose()

    assert response.status_code in {401, 403}
