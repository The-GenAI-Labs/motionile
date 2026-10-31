from collections.abc import Mapping, Sequence
from typing import Final

from pydantic import BaseModel, ConfigDict, JsonValue, SecretStr, ValidationError
from pydantic.alias_generators import to_camel

from motionile.engine.ai.search.domains import filter_results
from motionile.engine.ai.search.errors import SearchUnavailable
from motionile.engine.ai.search.models import SearchHttp, SearchResult, build_result, validate_request
from motionile.engine.ai.search.transport import post_json

EXA_BASE_URL: Final = "https://api.exa.ai"
SNIPPET_CHARACTERS: Final = 800


class ExaText(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, alias_generator=to_camel, populate_by_name=True)

    max_characters: int = SNIPPET_CHARACTERS


class ExaContents(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    text: ExaText = ExaText()


class ExaRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, alias_generator=to_camel, populate_by_name=True)

    query: str
    num_results: int
    type: str = "auto"
    moderation: bool = True
    contents: ExaContents = ExaContents()
    include_domains: list[str] | None = None
    exclude_domains: list[str] | None = None


class ExaItem(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, alias_generator=to_camel, populate_by_name=True)

    title: str | None = None
    url: str
    text: str | None = None
    score: float | None = None
    published_date: str | None = None


class ExaResponse(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    results: list[JsonValue] = []


def parse_items(payload: Mapping[str, object]) -> list[SearchResult]:
    try:
        envelope = ExaResponse.model_validate(payload)
    except ValidationError:
        raise SearchUnavailable("invalid_response") from None
    results: list[SearchResult] = []
    for raw in envelope.results:
        try:
            item = ExaItem.model_validate(raw)
        except ValidationError:
            continue
        result = build_result(item.title or "", item.url, item.text or "", item.published_date, item.score)
        if result is not None:
            results.append(result)
    return results


class ExaProvider:
    name = "exa"

    def __init__(
        self,
        http: SearchHttp,
        api_key: SecretStr,
        *,
        base_url: str = EXA_BASE_URL,
        user_agent: str | None = None,
    ) -> None:
        self._http = http
        self._api_key = api_key
        self._endpoint = f"{base_url.rstrip('/')}/search"
        self._user_agent = user_agent

    def __repr__(self) -> str:
        return f"ExaProvider(endpoint={self._endpoint!r})"

    async def search(
        self,
        query: str,
        *,
        max_results: int,
        safe_search: bool = True,
        include_domains: Sequence[str] = (),
        exclude_domains: Sequence[str] = (),
    ) -> list[SearchResult]:
        cleaned = validate_request(query, max_results)
        request = ExaRequest(
            query=cleaned,
            num_results=max_results,
            moderation=safe_search,
            include_domains=list(include_domains) or None,
            exclude_domains=list(exclude_domains) or None,
        )
        headers = {"x-api-key": self._api_key.get_secret_value()}
        if self._user_agent:
            headers["User-Agent"] = self._user_agent
        body = request.model_dump(by_alias=True, exclude_none=True)
        payload = await post_json(self._http, self._endpoint, headers, body)
        return filter_results(parse_items(payload), exclude_domains, include_domains)[:max_results]
