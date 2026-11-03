import html
import re
import secrets
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import quote, urlencode

import jwt
import orjson
from pydantic import SecretStr

from motionile.core.clock import Clock, SystemClock
from motionile.core.http.safe_client import SafeResponse
from motionile.modules.publishing.domain import ConnectionKind, Platform
from motionile.modules.publishing.providers.article_content import (
    ArticleContent,
    EmbedStyle,
    article_from,
    image_extension,
    read_image,
    truncate_words,
    youtube_embed_url,
    youtube_video_id,
)
from motionile.modules.publishing.providers.base import (
    AccountContext,
    AccountDraft,
    AccountIdentity,
    CheckpointSink,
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
from motionile.modules.publishing.providers.errors import (
    ErrorClass,
    ErrorRule,
    ProviderCallError,
    ProviderRejectedError,
)
from motionile.modules.publishing.providers.external_urls import safe_external_url
from motionile.modules.publishing.providers.json_payload import (
    UNREADABLE_CODE,
    UNREADABLE_RULE,
    JsonObject,
    as_object,
    body_object,
    failure,
    get_identifier,
    get_list,
    get_object,
    get_str,
    in_window,
    is_success,
    parse_body,
    parse_instant,
)
from motionile.modules.publishing.providers.redaction import RedactingHttp, client_secrets
from motionile.modules.publishing.providers.registry import provider_registry
from motionile.modules.publishing.providers.site_guard import (
    checked_site_url,
    host_of,
    redirected_elsewhere,
    stays_on_site,
)
from motionile.modules.publishing.providers.site_http import pinned_to_site

ADMIN_PATH = "/ghost/api/admin"
ADMIN_AUDIENCE = "/admin/"
TOKEN_BACKDATE_SECONDS = 30
TOKEN_LIFETIME_SECONDS = 270
DEFAULT_API_VERSION = "v6.0"
MIN_MAJOR_VERSION = 5
KEY_PATTERN = re.compile(r"^(?P<id>[0-9A-Za-z]{1,64}):(?P<secret>(?:[0-9a-fA-F]{2}){16,64})$")
MAJOR_VERSION = re.compile(r"^v?(\d+)\.")
MAX_COVER_BYTES = 8 * 1024 * 1024
MAX_TAGS = 10
MAX_TAG_CHARS = 191
MAX_EXCERPT_CHARS = 300
LIST_SIZE = 20
SITE_FIELD = "site_url"
KEY_FIELD = "admin_api_key"
VERSION_KEY = "api_version"
IFRAME_ALLOW = "accelerometer; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share"
COVER_SKIP_STATUSES = frozenset({400, 413, 415, 422})
HTTP_UNAUTHORIZED = 401
HTTP_FORBIDDEN = 403
HTTP_NOT_FOUND = 404
JSON_HEADERS = {"Content-Type": "application/json"}
SITE_HELP = (
    "The API URL shown on the custom integration page in Ghost Admin, for example https://example.ghost.io. Use the "
    "address of the admin if it differs from the public site, and include any subdirectory."
)
KEY_HELP = (
    "In Ghost Admin open Settings, then Integrations, and choose Add custom integration. Name it Motionile and copy "
    "the Admin API Key, which looks like 24 characters, a colon and 64 more. Regenerating the key there revokes the "
    "old one."
)
KEY_HELP_URL = "https://docs.ghost.org/admin-api"


@dataclass(frozen=True, slots=True, repr=False)
class AdminKey:
    key_id: str
    secret: str

    @property
    def raw(self) -> str:
        return f"{self.key_id}:{self.secret}"


def split_admin_key(value: str) -> AdminKey:
    match = KEY_PATTERN.fullmatch(value.strip())
    if match is None:
        raise ProviderRejectedError(
            "ghost_key_malformed",
            "The Admin API key must look like an identifier, a colon and a hexadecimal secret. Copy it again from "
            "the custom integration in Ghost Admin.",
        )
    return AdminKey(match.group("id"), match.group("secret"))


def admin_token(admin_key: AdminKey, now: datetime) -> str:
    issued_at = int(now.timestamp()) - TOKEN_BACKDATE_SECONDS
    claims = {"iat": issued_at, "exp": issued_at + TOKEN_LIFETIME_SECONDS, "aud": ADMIN_AUDIENCE}
    return jwt.encode(claims, bytes.fromhex(admin_key.secret), algorithm="HS256", headers={"kid": admin_key.key_id})


def accept_version(reported: str | None) -> str | None:
    match = MAJOR_VERSION.match(reported or "")
    return f"v{match.group(1)}.0" if match is not None else None


def admin_url(base: str, route: str, params: Mapping[str, str] | None = None) -> str:
    url = f"{base}/{route.strip('/')}/"
    if params:
        url = f"{url}?{urlencode(params, quote_via=quote)}"
    return url


def embed_block(content: ArticleContent) -> str | None:
    if content.embed_url is None:
        return None
    video_id = youtube_video_id(content.embed_url)
    if content.embed_style is EmbedStyle.NATIVE and video_id is not None:
        source = html.escape(youtube_embed_url(video_id), quote=True)
        return (
            "<!--kg-card-begin: html-->"
            f'<iframe width="560" height="315" src="{source}" title="Video" frameborder="0" '
            f'allow="{IFRAME_ALLOW}" allowfullscreen loading="lazy"></iframe>'
            "<!--kg-card-end: html-->"
        )
    escaped = html.escape(content.embed_url, quote=True)
    return f'<p><a href="{escaped}">Watch the video</a></p>'


def ghost_tags(tags: tuple[str, ...]) -> list[JsonValue]:
    return [tag[:MAX_TAG_CHARS] for tag in tags[:MAX_TAGS]]


def post_body(content: ArticleContent, feature_image: str | None) -> JsonObject:
    parts = [part for part in (embed_block(content), content.require_html()) if part]
    post: JsonObject = {
        "title": content.title,
        "html": "\n\n".join(parts),
        "status": "published" if content.publish else "draft",
    }
    tags = ghost_tags(content.tags)
    if tags:
        post["tags"] = tags
    if feature_image is not None:
        post["feature_image"] = feature_image
    if content.canonical_url is not None:
        post["canonical_url"] = content.canonical_url
    if content.summary is not None:
        post["custom_excerpt"] = truncate_words(content.summary, MAX_EXCERPT_CHARS)
    return {"posts": [post]}


def multipart_image(boundary: str, data: bytes, content_type: str, extension: str) -> bytes:
    head = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="cover.{extension}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n"
    ).encode()
    purpose = (
        f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nimage\r\n--{boundary}--\r\n'
    ).encode()
    return head + data + purpose


@dataclass(frozen=True, slots=True)
class Outgoing:
    method: str
    url: str
    body: bytes | None = None
    headers: Mapping[str, str] = field(default_factory=dict[str, str])


@dataclass(frozen=True, slots=True, repr=False)
class GhostLink:
    site: str
    key: AdminKey
    version: str

    @property
    def base(self) -> str:
        return f"{self.site}{ADMIN_PATH}"


def public_post_url(url: str | None, link: GhostLink, context: AccountContext) -> str | None:
    public = context.metadata.get("publicUrl")
    hosts = [host_of(public)] if isinstance(public, str) else []
    return safe_external_url(url, host_of(link.site), *hosts)


@provider_registry.register
class GhostProvider(PublisherProvider):
    descriptor = ProviderDescriptor(
        platform=Platform.GHOST,
        kind=ConnectionKind.API_KEY,
        allowed_hosts=None,
        credential_fields=(
            CredentialField(SITE_FIELD, "API URL", secret=False, max_length=255, help=SITE_HELP),
            CredentialField(KEY_FIELD, "Admin API key", max_length=200, help=KEY_HELP, help_url=KEY_HELP_URL),
        ),
    )
    error_rules = (
        UNREADABLE_RULE,
        ErrorRule(
            ErrorClass.AUTH,
            "ghost_auth_failed",
            platform_codes=frozenset({"UnauthorizedError", "NoPermissionError"}),
        ),
    )

    def __init__(self, config: ProviderConfig, http: ProviderHttp, clock: Clock | None = None) -> None:
        super().__init__(config, http)
        self.http = RedactingHttp(http, client_secrets(config))
        self.clock: Clock = clock or SystemClock()

    async def connect(self, request: ConnectRequest) -> ConnectResult:
        site = checked_site_url(self._field(request, SITE_FIELD))
        key = split_admin_key(self._field(request, KEY_FIELD))
        info = await self._site_info(site)
        version = accept_version(get_str(info, "version"))
        if version is None or int(version[1:].split(".")[0]) < MIN_MAJOR_VERSION:
            raise ProviderRejectedError(
                "ghost_version_unsupported", f"Motionile supports Ghost {MIN_MAJOR_VERSION} and newer."
            )
        link = GhostLink(site, key, version)
        try:
            await self._probe_key(link)
        except ProviderCallError as error:
            if error.status_code in {HTTP_UNAUTHORIZED, HTTP_FORBIDDEN}:
                raise ProviderRejectedError(
                    "ghost_key_rejected",
                    "Ghost rejected the Admin API key. Copy the key again from the custom integration; the "
                    "integration must still exist.",
                ) from None
            raise
        tokens = TokenSet(access_token=SecretStr(key.raw), extra={SITE_FIELD: site, VERSION_KEY: version})
        return ConnectResult((AccountDraft(self._identity(site, info), tokens),))

    async def refresh(self, context: AccountContext) -> TokenSet:
        return context.tokens

    async def validate(self, context: AccountContext) -> ValidationResult:
        link = self._link(context)
        info = await self._site_info(link.site)
        await self._probe_key(link)
        return ValidationResult(identity=self._identity(link.site, info))

    async def upload(
        self, context: AccountContext, handle: UploadHandle, request: PublishRequest, sink: CheckpointSink
    ) -> UploadHandle:
        current = await self._cover(self._link(context), handle, request)
        await sink.save(current)
        return current

    async def publish(self, context: AccountContext, handle: UploadHandle, request: PublishRequest) -> PublishResult:
        link = self._link(context)
        content = article_from(request)
        prepared = await self._cover(link, handle, request)
        stored = prepared.state.get("featureImage")
        feature_image = stored if isinstance(stored, str) else content.cover_url
        payload = orjson.dumps(post_body(content, feature_image))
        response = await self._send(
            link, Outgoing("POST", admin_url(link.base, "posts", {"source": "html"}), payload, JSON_HEADERS)
        )
        if not is_success(response):
            raise self._failure(response, link)
        posts = get_list(as_object(parse_body(response)) or {}, "posts")
        created = as_object(posts[0]) if posts else None
        post_id = get_identifier(created, "id") if created is not None else None
        if created is None or post_id is None:
            raise ProviderCallError(
                "Ghost accepted the post but did not say which one it is.",
                status_code=response.status_code,
                platform_code=UNREADABLE_CODE,
            )
        return PublishResult(
            external_post_id=post_id, external_url=public_post_url(get_str(created, "url"), link, context)
        )

    async def fetch_status(self, context: AccountContext, query: StatusQuery) -> StatusResult:
        link = self._link(context)
        response = await self._send(
            link,
            Outgoing(
                "GET",
                admin_url(
                    link.base,
                    "posts",
                    {
                        "order": "created_at desc",
                        "limit": str(LIST_SIZE),
                        "fields": "id,title,slug,url,status,created_at,updated_at",
                    },
                ),
            ),
        )
        if not is_success(response):
            raise self._failure(response, link)
        for entry in get_list(as_object(parse_body(response)) or {}, "posts"):
            item = as_object(entry)
            post_id = get_identifier(item, "id") if item is not None else None
            if item is None or post_id is None:
                continue
            same_id = query.external_post_id is not None and post_id == query.external_post_id
            same_title = query.title is not None and get_str(item, "title") == query.title
            moments = (parse_instant(get_str(item, "created_at")), parse_instant(get_str(item, "updated_at")))
            if same_id or (same_title and any(in_window(moment, query) for moment in moments)):
                return StatusResult(PostState.PUBLISHED, post_id, public_post_url(get_str(item, "url"), link, context))
        return StatusResult(PostState.NOT_FOUND)

    @staticmethod
    def _field(request: ConnectRequest, name: str) -> str:
        secret = request.credentials.get(name)
        value = secret.get_secret_value().strip() if secret is not None else ""
        if not value:
            raise ProviderRejectedError(f"ghost_{name}_missing", f"Enter the {name.replace('_', ' ')}.")
        return value

    def _link(self, context: AccountContext) -> GhostLink:
        extra = context.tokens.extra
        site = checked_site_url(extra.get(SITE_FIELD, ""))
        key = split_admin_key(context.tokens.access_token.get_secret_value())
        version = accept_version(extra.get(VERSION_KEY)) or self.config.api_version or DEFAULT_API_VERSION
        return GhostLink(site, key, version)

    @staticmethod
    def _identity(site: str, info: JsonObject) -> AccountIdentity:
        host = host_of(site)
        icon = get_str(info, "icon") or get_str(info, "logo")
        public_url = safe_external_url(get_str(info, "url"))
        metadata: JsonObject = {"siteUrl": site}
        if public_url is not None:
            metadata["publicUrl"] = public_url
        if (version := get_str(info, "version")) is not None:
            metadata["version"] = version
        return AccountIdentity(
            external_id=site,
            handle=host,
            display_name=get_str(info, "title") or host,
            avatar_url=safe_external_url(icon),
            account_type="blog",
            metadata=metadata,
        )

    async def _site_info(self, site: str) -> JsonObject:
        response = await pinned_to_site(self.http, site).request(
            "GET", admin_url(f"{site}{ADMIN_PATH}", "site"), headers={"Accept": "application/json"}
        )
        if is_success(response) and not stays_on_site(response.url, site):
            raise redirected_elsewhere(response.url)
        info = get_object(as_object(parse_body(response)) or {}, "site") if is_success(response) else None
        if info is None or get_str(info, "version") is None:
            raise ProviderRejectedError(
                "ghost_not_found",
                "This address does not answer like a Ghost site. Check the API URL, including any subdirectory.",
            )
        return info

    async def _probe_key(self, link: GhostLink) -> None:
        response = await self._send(
            link, Outgoing("GET", admin_url(link.base, "posts", {"limit": "1", "fields": "id"}))
        )
        if not is_success(response):
            raise self._failure(response, link)

    async def _cover(self, link: GhostLink, handle: UploadHandle, request: PublishRequest) -> UploadHandle:
        if "featureImage" in handle.state:
            return UploadHandle(state=handle.state, bytes_sent=handle.bytes_sent, completed=True)
        state: dict[str, JsonValue] = dict(handle.state)
        state["featureImage"] = await self._upload_cover(link, request)
        return UploadHandle(state=state, bytes_sent=handle.bytes_sent, completed=True)

    async def _upload_cover(self, link: GhostLink, request: PublishRequest) -> str | None:
        source = request.thumbnail
        extension = image_extension(source) if source is not None else None
        if source is None or extension is None:
            return None
        data = await read_image(source, MAX_COVER_BYTES, self._fetch_signed)
        if data is None:
            return None
        boundary = f"motionile-{secrets.token_hex(16)}"
        response = await self._send(
            link,
            Outgoing(
                "POST",
                admin_url(link.base, "images/upload"),
                multipart_image(boundary, data, source.content_type, extension),
                {"Content-Type": f"multipart/form-data; boundary={boundary}"},
            ),
        )
        if is_success(response):
            return self._uploaded_url(as_object(parse_body(response)) or {})
        if response.status_code in COVER_SKIP_STATUSES:
            return None
        raise self._failure(response, link)

    @staticmethod
    def _uploaded_url(body: JsonObject) -> str | None:
        images = get_list(body, "images")
        first = as_object(images[0]) if images else None
        url = get_str(first, "url") if first is not None else None
        return url if url is not None and url.startswith("https://") else None

    async def _fetch_signed(self, url: str, max_bytes: int) -> bytes | None:
        response = await self.http.request("GET", url, max_bytes=max_bytes)
        return response.content if is_success(response) else None

    async def _send(self, link: GhostLink, outgoing: Outgoing) -> SafeResponse:
        token = admin_token(link.key, self.clock.now())
        response = await pinned_to_site(self.http, link.site).request(
            outgoing.method,
            outgoing.url,
            headers={
                "Authorization": f"Ghost {token}",
                "Accept-Version": link.version,
                "Accept": "application/json",
                **outgoing.headers,
            },
            content=outgoing.body,
        )
        if not stays_on_site(response.url, link.site):
            raise redirected_elsewhere(response.url)
        return response

    @staticmethod
    def _failure(response: SafeResponse, link: GhostLink) -> ProviderCallError:
        errors = get_list(body_object(response), "errors")
        first = as_object(errors[0]) if errors else None
        message = get_str(first, "message") if first is not None else None
        code = (get_str(first, "type") or get_str(first, "errorType")) if first is not None else None
        return failure(response, (link.key.raw, link.key.secret), message=message, platform_code=code)
