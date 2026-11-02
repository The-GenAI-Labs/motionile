from typing import Final

import httpx

from motionile.core.config import OutboundHttpSettings, Settings
from motionile.core.http.safe_client import SafeHttpClient
from motionile.core.resources import Resources

CLIENT_KEY: Final = "knowledge"
FIXTURE_HOST: Final = "127.0.0.1"
FIXTURE_PORT: Final = 8765
FIXTURE_ORIGIN: Final = f"http://{FIXTURE_HOST}:{FIXTURE_PORT}"
CLIENT_MAX_RESPONSE_BYTES: Final = 52_428_800


class LoopbackFixtureHttpClient(SafeHttpClient):
    def __init__(self, settings: OutboundHttpSettings, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        super().__init__(settings, insecure_test_origins=[FIXTURE_ORIGIN], transport=transport)


def build_fetch_client(settings: Settings) -> SafeHttpClient:
    outbound = settings.outbound_http.model_copy(update={"max_response_bytes": CLIENT_MAX_RESPONSE_BYTES})
    if settings.knowledge.allow_private_fetch_for_tests:
        return LoopbackFixtureHttpClient(outbound)
    return SafeHttpClient(outbound)


def fetch_client_for(resources: Resources) -> SafeHttpClient:
    client = resources.provider_clients.get(CLIENT_KEY)
    if client is None:
        client = build_fetch_client(resources.settings)
        resources.provider_clients[CLIENT_KEY] = client
    return client
