from typing import Final

import httpx

from motionile.core.config import Settings
from motionile.core.http.safe_client import DEFAULT_PORTS, SafeHttpClient, ValidatedTarget
from motionile.core.resources import Resources

CLIENT_KEY: Final = "knowledge"
LOOPBACK_HOSTS: Final = frozenset({"127.0.0.1", "localhost", "[::1]", "::1"})
CLIENT_MAX_RESPONSE_BYTES: Final = 52_428_800


class LoopbackFixtureHttpClient(SafeHttpClient):
    async def validate(self, url: httpx.URL) -> ValidatedTarget:
        host = url.host.lower()
        if host in LOOPBACK_HOSTS and url.scheme in DEFAULT_PORTS:
            port = url.port or DEFAULT_PORTS[url.scheme]
            self.insecure_test_origins = self.insecure_test_origins | {f"{url.scheme}://{host}:{port}"}
        return await super().validate(url)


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
