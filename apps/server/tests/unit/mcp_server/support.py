from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from typing import Any

from mcp import Client
from mcp.client.context import ClientRequestContext
from mcp.server import Server
from mcp.server.context import ServerRequestContext
from mcp_types import ElicitRequestParams, ElicitResult
from tests.fakes.mcp import MEDIA_ORIGIN, World, build_world

from motionile.mcp.backend.skills import engine_authoring_guide
from motionile.mcp.principal import McpPrincipal
from motionile.mcp.resource_catalog import ResourceCatalog
from motionile.mcp.server import McpApplication
from motionile.mcp.subscriptions import PubSub, RedisSubscriptionBus
from motionile.mcp.tools import core_registry

MODERN = "2026-07-28"
LEGACY = "legacy"
STATE_KEY = "motionile-unit-test-request-state-key-0001"

type Answer = Callable[[ElicitRequestParams], ElicitResult]


def no_pubsub() -> PubSub:
    raise AssertionError("the subscription bus is not started in unit tests")


def new_world(**overrides: Any) -> World:
    return build_world(engine_authoring_guide(), **overrides)


def server_for(world: World, principal: McpPrincipal | None) -> Server[Any]:
    def principal_of(_: ServerRequestContext[Any, Any]) -> McpPrincipal | None:
        return principal

    return McpApplication(
        registry=core_registry(),
        runtime=world.runtime,
        resources=ResourceCatalog(world.runtime, MEDIA_ORIGIN),
        bus=RedisSubscriptionBus(no_pubsub, "mo"),
        principal_of=principal_of,
        request_state_keys=[STATE_KEY],
    ).build()


@asynccontextmanager
async def connected(
    world: World, principal: McpPrincipal | None, *, mode: str = MODERN, answer: Answer | None = None
) -> AsyncGenerator[Client]:
    callback = None
    if answer is not None:

        async def elicit(context: ClientRequestContext, params: ElicitRequestParams) -> ElicitResult:
            del context
            return answer(params)

        callback = elicit
    async with Client(
        server_for(world, principal), mode=mode, raise_exceptions=True, elicitation_callback=callback, cache=None
    ) as client:
        yield client


def accept(_: ElicitRequestParams) -> ElicitResult:
    return ElicitResult(action="accept", content={"confirm": True})


def decline(_: ElicitRequestParams) -> ElicitResult:
    return ElicitResult(action="decline")


def cancel(_: ElicitRequestParams) -> ElicitResult:
    return ElicitResult(action="cancel")


def unticked(_: ElicitRequestParams) -> ElicitResult:
    return ElicitResult(action="accept", content={"confirm": False})
