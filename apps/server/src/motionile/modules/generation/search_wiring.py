from typing import Final

from motionile.core.config import Settings
from motionile.core.http.safe_client import SafeHttpClient
from motionile.core.resources import Resources
from motionile.engine.ai.search import ExaProvider, FakeSearchProvider, SearchProvider, SearchResult, TavilyProvider

CLIENT_KEY: Final = "search"
PROVIDER_KEY: Final = "generation.search_provider"
SEARCH_HOSTS: Final = ("api.tavily.com", "api.exa.ai")
FIXTURE_PAGE_URL: Final = "http://127.0.0.1:8765/dns-guide.html"
FIXTURE_PAGE_TITLE: Final = "How DNS resolution works"
FIXTURE_PAGE_SNIPPET: Final = "The Domain Name System maps names to addresses through a chain of resolvers."


class SearchKeyMissingError(RuntimeError):
    def __init__(self, provider: str) -> None:
        super().__init__(f"the search provider {provider} has no API key")


def fixture_results(query: str) -> list[SearchResult]:
    del query
    return [SearchResult(title=FIXTURE_PAGE_TITLE, url=FIXTURE_PAGE_URL, snippet=FIXTURE_PAGE_SNIPPET)]


def search_client_for(resources: Resources) -> SafeHttpClient:
    client = resources.provider_clients.get(CLIENT_KEY)
    if client is None:
        client = SafeHttpClient(resources.settings.outbound_http, allowed_hosts=SEARCH_HOSTS)
        resources.provider_clients[CLIENT_KEY] = client
    return client


def build_search_provider(settings: Settings, client: SafeHttpClient) -> SearchProvider:
    search = settings.search
    if settings.is_fake_providers or search.provider == "fake":
        return FakeSearchProvider({}, fallback=fixture_results)
    key = search.api_key
    if key is None:
        raise SearchKeyMissingError(search.provider)
    if search.provider == "exa":
        return ExaProvider(client, key, user_agent=search.user_agent)
    return TavilyProvider(client, key, user_agent=search.user_agent)


def search_provider_for(resources: Resources) -> SearchProvider:
    return resources.shared_instance(
        PROVIDER_KEY, lambda: build_search_provider(resources.settings, search_client_for(resources))
    )
