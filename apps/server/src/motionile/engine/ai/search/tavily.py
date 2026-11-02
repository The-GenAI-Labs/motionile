from collections.abc import Mapping, Sequence
from typing import Final

from pydantic import BaseModel, ConfigDict, JsonValue, SecretStr, ValidationError

from motionile.engine.ai.search.domains import filter_results
from motionile.engine.ai.search.errors import SearchUnavailable
from motionile.engine.ai.search.models import SearchHttp, SearchResult, build_result, validate_request
from motionile.engine.ai.search.transport import post_json

TAVILY_BASE_URL: Final = "https://api.tavily.com"


class TavilyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    query: str
    max_results: int
    search_depth: str = "basic"
    topic: str = "general"
    include_answer: bool = False
    include_raw_content: bool = False
    include_images: bool = False
    include_domains: list[str] | None = None
    exclude_domains: list[str] | None = None


class TavilyItem(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    title: str = ""
    url: str
    content: str = ""
    score: float | None = None
    published_date: str | None = None


class TavilyResponse(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    results: list[JsonValue] = []


def parse_items(payload: Mapping[str, object]) -> list[SearchResult]:
    try:
        envelope = TavilyResponse.model_validate(payload)
    except ValidationError:
        raise SearchUnavailable("invalid_response") from None
    results: list[SearchResult] = []
    for raw in envelope.results:
        try:
            item = TavilyItem.model_validate(raw)
        except ValidationError:
            continue
        result = build_result(item.title, item.url, item.content, item.published_date, item.score)
        if result is not None:
            results.append(result)
    return results


class TavilyProvider:
    name = "tavily"

    def __init__(
        self,
        http: SearchHttp,
        api_key: SecretStr,
        *,
        base_url: str = TAVILY_BASE_URL,
        user_agent: str | None = None,
    ) -> None:
        self._http = http
        self._api_key = api_key
        self._endpoint = f"{base_url.rstrip('/')}/search"
        self._user_agent = user_agent

    def __repr__(self) -> str:
        return f"TavilyProvider(endpoint={self._endpoint!r})"

    async def search(
        self,
        query: str,
        *,
        max_results: int,
        safe_search: bool = True,
        include_domains: Sequence[str] = (),
        exclude_domains: Sequence[str] = (),
    ) -> list[SearchResult]:
        if not safe_search:
            raise ValueError("this provider only runs with safe search")
        cleaned = validate_request(query, max_results)
        request = TavilyRequest(
            query=cleaned,
            max_results=max_results,
            include_domains=list(include_domains) or None,
            exclude_domains=list(exclude_domains) or None,
        )
        headers = {"Authorization": f"Bearer {self._api_key.get_secret_value()}"}
        if self._user_agent:
            headers["User-Agent"] = self._user_agent
        payload = await post_json(self._http, self._endpoint, headers, request.model_dump(exclude_none=True))
        return filter_results(parse_items(payload), exclude_domains, include_domains)[:max_results]
