import re
from collections.abc import Mapping
from datetime import datetime

import orjson
from pydantic import SecretStr

from motionile.core.clock import Clock, SystemClock
from motionile.core.http.safe_client import SafeResponse
from motionile.modules.publishing.domain import ConnectionKind, Platform
from motionile.modules.publishing.providers.article_content import (
    ArticleContent,
    EmbedStyle,
    article_from,
    truncate_words,
    youtube_video_id,
    youtube_watch_url,
)
from motionile.modules.publishing.providers.base import (
    AccountContext,
    AccountDraft,
    AccountIdentity,
    ConnectRequest,
    ConnectResult,
    CredentialField,
    JsonValue,
    PostState,
    ProviderConfig,
    ProviderDescriptor,
    ProviderHttp,
    PublisherProvider,
    PublishRequest,
    PublishResult,
    StatusQuery,
    StatusResult,
    TokenSet,
    UploadHandle,
    ValidationResult,
)
from motionile.modules.publishing.providers.errors import ProviderCallError, ProviderRejectedError
from motionile.modules.publishing.providers.external_urls import safe_external_url
from motionile.modules.publishing.providers.json_payload import (
    UNREADABLE_CODE,
    UNREADABLE_RULE,
    JsonObject,
    as_list,
    as_object,
    body_object,
    failure,
    get_identifier,
    get_str,
    in_window,
    invalid_article,
    is_success,
    parse_body,
    parse_instant,
    read_object,
)
from motionile.modules.publishing.providers.redaction import RedactingHttp, client_secrets
from motionile.modules.publishing.providers.registry import provider_registry

DEVTO_HOST = "dev.to"
API_BASE = f"https://{DEVTO_HOST}/api"
ACCEPT_HEADER = "application/vnd.forem.api-v1+json"
KEY_HEADER = "api-key"
MAX_TAGS = 4
LIST_PAGE_SIZE = 100
DESCRIPTION_CHARS = 150
HTTP_UNAUTHORIZED = 401
KEY_FIELD = "api_key"
LIQUID_OPENERS = ("{%", "{{")
LIQUID_END_RAW = re.compile(r"\{%-?\s*endraw\s*-?%\}")
NON_ALPHANUMERIC = re.compile(r"[^a-z0-9]")
TIMESTAMP_FIELDS = ("created_at", "published_at", "published_timestamp")
KEY_HELP = (
    "Open Settings, then Extensions on dev.to. Under DEV API Keys enter a description such as Motionile, choose "
    "Generate API Key and paste the key here. Revoke it there at any time."
)
KEY_HELP_URL = "https://dev.to/settings/extensions"


def devto_tags(tags: tuple[str, ...]) -> list[str]:
    seen: set[str] = set()
    cleaned: list[str] = []
    for tag in tags:
        normalized = NON_ALPHANUMERIC.sub("", tag.lower())
        if normalized and normalized not in seen:
            seen.add(normalized)
            cleaned.append(normalized)
    return cleaned[:MAX_TAGS]


def guard_liquid(markdown: str) -> str:
    if not any(opener in markdown for opener in LIQUID_OPENERS):
        return markdown
    if LIQUID_END_RAW.search(markdown):
        raise invalid_article("The article contains template syntax that Dev.to cannot show safely.")
    return f"{{% raw %}}\n{markdown}\n{{% endraw %}}"


def embed_block(content: ArticleContent) -> str | None:
    if content.embed_url is None:
        return None
    video_id = youtube_video_id(content.embed_url)
    if content.embed_style is EmbedStyle.NATIVE and video_id is not None:
        return f"{{% embed {youtube_watch_url(video_id)} %}}"
    safe_url = content.embed_url.replace("(", "%28").replace(")", "%29")
    return f"[Watch the video]({safe_url})"


def article_payload(content: ArticleContent) -> JsonObject:
    parts = [part for part in (embed_block(content), guard_liquid(content.require_markdown())) if part]
    article: JsonObject = {
        "title": content.title,
        "body_markdown": "\n\n".join(parts),
        "published": content.publish,
    }
    tags = devto_tags(content.tags)
    if tags:
        article["tags"] = ",".join(tags)
    if content.cover_url is not None:
        article["main_image"] = content.cover_url
    if content.canonical_url is not None:
        article["canonical_url"] = content.canonical_url
    if content.summary is not None:
        article["description"] = truncate_words(content.summary, DESCRIPTION_CHARS)
    return {"article": article}


def article_moment(item: Mapping[str, JsonValue]) -> datetime | None:
    for name in TIMESTAMP_FIELDS:
        moment = parse_instant(get_str(item, name))
        if moment is not None:
            return moment
    return None


@provider_registry.register
class DevtoProvider(PublisherProvider):
    descriptor = ProviderDescriptor(
        platform=Platform.DEVTO,
        kind=ConnectionKind.API_KEY,
        allowed_hosts=(DEVTO_HOST,),
        credential_fields=(
            CredentialField(KEY_FIELD, "Dev.to API key", max_length=256, help=KEY_HELP, help_url=KEY_HELP_URL),
        ),
    )
    error_rules = (UNREADABLE_RULE,)

    def __init__(self, config: ProviderConfig, http: ProviderHttp, clock: Clock | None = None) -> None:
        super().__init__(config, http)
        self.http = RedactingHttp(http, client_secrets(config))
        self.clock: Clock = clock or SystemClock()

    async def connect(self, request: ConnectRequest) -> ConnectResult:
        secret = request.credentials.get(KEY_FIELD)
        if secret is None or not secret.get_secret_value().strip():
            raise ProviderRejectedError("devto_key_missing", "Enter the Dev.to API key.")
        key = secret.get_secret_value().strip()
        try:
            identity = await self._identity(key)
        except ProviderCallError as error:
            if error.status_code == HTTP_UNAUTHORIZED:
                raise ProviderRejectedError(
                    "devto_key_rejected", "Dev.to rejected the API key. Generate a new key and try again."
                ) from None
            raise
        return ConnectResult((AccountDraft(identity, TokenSet(access_token=SecretStr(key))),))

    async def refresh(self, context: AccountContext) -> TokenSet:
        return context.tokens

    async def validate(self, context: AccountContext) -> ValidationResult:
        identity = await self._identity(self._key(context))
        return ValidationResult(identity=identity)

    async def publish(self, context: AccountContext, handle: UploadHandle, request: PublishRequest) -> PublishResult:
        del handle
        key = self._key(context)
        content = article_from(request)
        started = self.clock.now()
        response = await self.http.request(
            "POST",
            f"{API_BASE}/articles",
            headers=self._headers(key, json_body=True),
            content=orjson.dumps(article_payload(content)),
        )
        if not is_success(response):
            raise self._failure(response, key)
        created = as_object(parse_body(response)) or {}
        post_id = get_identifier(created, "id")
        url = get_str(created, "url")
        if post_id is not None and url is not None:
            return PublishResult(external_post_id=post_id, external_url=safe_external_url(url))
        lookup = StatusQuery(started, self.clock.now(), external_post_id=post_id, title=content.title)
        found = await self._find(key, lookup)
        if found is not None:
            return PublishResult(external_post_id=found[0], external_url=found[1])
        if post_id is not None:
            return PublishResult(external_post_id=post_id)
        raise ProviderCallError(
            "Dev.to accepted the article but did not say which one it is.",
            status_code=response.status_code,
            platform_code=UNREADABLE_CODE,
        )

    async def fetch_status(self, context: AccountContext, query: StatusQuery) -> StatusResult:
        found = await self._find(self._key(context), query)
        if found is None:
            return StatusResult(PostState.NOT_FOUND)
        return StatusResult(PostState.PUBLISHED, external_post_id=found[0], external_url=found[1])

    async def _identity(self, key: str) -> AccountIdentity:
        response = await self.http.request("GET", f"{API_BASE}/users/me", headers=self._headers(key))
        if not is_success(response):
            raise self._failure(response, key)
        profile = read_object(response)
        user_id = get_identifier(profile, "id")
        username = get_str(profile, "username")
        external_id = user_id or username
        if external_id is None:
            raise ProviderRejectedError("devto_identity_unreadable", "Dev.to did not return an account for this key.")
        return AccountIdentity(
            external_id=external_id,
            handle=username,
            display_name=get_str(profile, "name") or username,
            avatar_url=safe_external_url(get_str(profile, "profile_image")),
            account_type="member",
            metadata={"username": username} if username else {},
        )

    async def _find(self, key: str, query: StatusQuery) -> tuple[str, str | None] | None:
        response = await self.http.request(
            "GET", f"{API_BASE}/articles/me/all?per_page={LIST_PAGE_SIZE}", headers=self._headers(key)
        )
        if not is_success(response):
            raise self._failure(response, key)
        body = parse_body(response)
        for entry in as_list(body) if body is not None else []:
            item = as_object(entry)
            if item is None:
                continue
            item_id = get_identifier(item, "id")
            if item_id is None:
                continue
            same_id = query.external_post_id is not None and item_id == query.external_post_id
            same_title = query.title is not None and get_str(item, "title") == query.title
            if same_id or (same_title and in_window(article_moment(item), query)):
                return item_id, safe_external_url(get_str(item, "url"))
        return None

    def _failure(self, response: SafeResponse, key: str) -> ProviderCallError:
        body = body_object(response)
        return failure(response, (key,), message=get_str(body, "error") or get_str(body, "message"))

    @staticmethod
    def _key(context: AccountContext) -> str:
        return context.tokens.access_token.get_secret_value()

    @staticmethod
    def _headers(key: str, *, json_body: bool = False) -> dict[str, str]:
        headers = {KEY_HEADER: key, "Accept": ACCEPT_HEADER}
        if json_body:
            headers["Content-Type"] = "application/json"
        return headers
