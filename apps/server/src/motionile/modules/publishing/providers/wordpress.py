import base64
import html
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import orjson
from pydantic import SecretStr

from motionile.core.http.safe_client import ResponseTooLargeError, SafeResponse
from motionile.modules.publishing.domain import ConnectionKind, Platform
from motionile.modules.publishing.providers.article_content import (
    ArticleContent,
    EmbedStyle,
    article_from,
    image_extension,
    read_image,
    truncate_words,
    youtube_video_id,
    youtube_watch_url,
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
    as_list,
    as_object,
    body_object,
    failure,
    get_identifier,
    get_int,
    get_object,
    get_str,
    in_window,
    is_success,
    parse_body,
    parse_instant,
    read_object,
)
from motionile.modules.publishing.providers.redaction import RedactingHttp, client_secrets
from motionile.modules.publishing.providers.registry import provider_registry
from motionile.modules.publishing.providers.site_guard import (
    checked_site_url,
    host_of,
    redirected_elsewhere,
    same_origin_endpoint,
    stays_on_site,
)
from motionile.modules.publishing.providers.site_http import pinned_to_site

REST_NAMESPACE = "wp/v2"
LINK_RELATION = re.compile(r"<([^>]+)>\s*;\s*rel=\"?https://api\.w\.org/\"?", re.IGNORECASE)
MAX_INDEX_BYTES = 3_000_000
MAX_COVER_BYTES = 8 * 1024 * 1024
MAX_TAGS = 10
MAX_EXCERPT_CHARS = 300
LIST_SIZE = 20
SEARCH_PAGE = 100
MAX_EXTERNAL_ID_CHARS = 255
HTTP_UNAUTHORIZED = 401
HTTP_FORBIDDEN = 403
HTTP_BAD_REQUEST = 400
HTTP_PRECONDITION_FAILED = 412
SITE_FIELD = "site_url"
USERNAME_FIELD = "username"
APPLICATION_FIELD = "application_password"
ROOT_KEY = "rest_root"
REQUIRED_CAPABILITY = "edit_posts"
REPORTED_CAPABILITIES = ("edit_posts", "publish_posts", "upload_files")
SITE_HELP = (
    "The address of your WordPress site, for example https://example.com. It must use https and be reachable from "
    "the internet. If WordPress lives in a folder, include it."
)
USERNAME_HELP = "The username you sign in with on this WordPress site."
APPLICATION_HELP = (
    "In wp-admin open Users, then Profile. In the Application Passwords section enter a name such as Motionile and "
    "choose Add New Application Password. Copy the password shown once; spaces are optional. Revoke it there at any "
    "time."
)
APPLICATION_HELP_URL = "https://make.wordpress.org/core/2020/11/05/application-passwords-integration-guide/"
STATUS_LIST = "draft,publish,pending,future,private"


def rest_url(root: str, route: str, params: Mapping[str, str] | None = None) -> str:
    parts = urlsplit(root)
    query = dict(parse_qsl(parts.query))
    path = parts.path or "/"
    clean_route = route.strip("/")
    if "rest_route" in query:
        base = query["rest_route"].rstrip("/")
        query["rest_route"] = f"{base}/{clean_route}" if clean_route else f"{base}/"
    elif clean_route:
        path = f"{path.rstrip('/')}/{clean_route}"
    query.update(params or {})
    return urlunsplit(("https", parts.netloc, path, urlencode(query), ""))


def basic_authorization(username: str, password: str) -> str:
    return "Basic " + base64.b64encode(f"{username}:{password}".encode()).decode("ascii")


def embed_block(content: ArticleContent) -> str | None:
    if content.embed_url is None:
        return None
    video_id = youtube_video_id(content.embed_url)
    if content.embed_style is EmbedStyle.NATIVE and video_id is not None:
        url = youtube_watch_url(video_id)
        attributes = orjson.dumps(
            {
                "url": url,
                "type": "video",
                "providerNameSlug": "youtube",
                "responsive": True,
                "className": "wp-embed-aspect-16-9 wp-has-aspect-ratio",
            }
        ).decode()
        return (
            f"<!-- wp:embed {attributes} -->\n"
            '<figure class="wp-block-embed is-type-video is-provider-youtube wp-block-embed-youtube '
            'wp-embed-aspect-16-9 wp-has-aspect-ratio"><div class="wp-block-embed__wrapper">\n'
            f"{url}\n</div></figure>\n<!-- /wp:embed -->"
        )
    escaped = html.escape(content.embed_url, quote=True)
    return f'<p><a href="{escaped}">Watch the video</a></p>'


def attribution(content: ArticleContent) -> str | None:
    if content.canonical_url is None:
        return None
    escaped = html.escape(content.canonical_url, quote=True)
    return f'<p>Originally published at <a href="{escaped}">{escaped}</a>.</p>'


def post_body(content: ArticleContent, tag_ids: list[JsonValue], featured_media: int | None) -> JsonObject:
    parts = [part for part in (embed_block(content), content.require_html(), attribution(content)) if part]
    body: JsonObject = {
        "title": content.title,
        "content": "\n\n".join(parts),
        "status": "publish" if content.publish else "draft",
    }
    if content.summary is not None:
        body["excerpt"] = truncate_words(content.summary, MAX_EXCERPT_CHARS)
    if tag_ids:
        body["tags"] = tag_ids
    if featured_media is not None:
        body["featured_media"] = featured_media
    return body


def api_namespaces(index: JsonObject) -> list[str]:
    return [item for item in as_list(index.get("namespaces")) if isinstance(item, str)]


def post_title(item: JsonObject) -> str | None:
    title = item.get("title")
    if isinstance(title, str):
        return title
    fields = as_object(title)
    if fields is None:
        return None
    raw = get_str(fields, "raw")
    if raw is not None:
        return raw
    rendered = get_str(fields, "rendered")
    return html.unescape(rendered) if rendered is not None else None


JSON_HEADERS = {"Content-Type": "application/json"}
COVER_SKIP_STATUSES = frozenset({400, 401, 403, 413, 415})


@dataclass(frozen=True, slots=True, repr=False)
class SiteLink:
    site: str
    root: str
    username: str
    password: str

    @property
    def authorization(self) -> str:
        return basic_authorization(self.username, self.password)

    @property
    def secrets(self) -> tuple[str, ...]:
        return (self.password, self.authorization, self.authorization.removeprefix("Basic "))


@dataclass(frozen=True, slots=True)
class Outgoing:
    method: str
    url: str
    body: bytes | None = None
    headers: Mapping[str, str] = field(default_factory=dict[str, str])


def with_state(handle: UploadHandle, **updates: JsonValue) -> UploadHandle:
    state: dict[str, JsonValue] = dict(handle.state)
    state.update(updates)
    return UploadHandle(state=state, bytes_sent=handle.bytes_sent, completed=handle.completed)


@provider_registry.register
class WordpressProvider(PublisherProvider):
    descriptor = ProviderDescriptor(
        platform=Platform.WORDPRESS,
        kind=ConnectionKind.API_KEY,
        allowed_hosts=None,
        credential_fields=(
            CredentialField(SITE_FIELD, "Site address", secret=False, max_length=255, help=SITE_HELP),
            CredentialField(USERNAME_FIELD, "Username", secret=False, max_length=100, help=USERNAME_HELP),
            CredentialField(
                APPLICATION_FIELD,
                "Application password",
                max_length=128,
                help=APPLICATION_HELP,
                help_url=APPLICATION_HELP_URL,
            ),
        ),
    )
    error_rules = (
        UNREADABLE_RULE,
        ErrorRule(ErrorClass.TRANSIENT, "wordpress_upload_hash_mismatch", status_codes=frozenset({412})),
    )

    def __init__(self, config: ProviderConfig, http: ProviderHttp) -> None:
        super().__init__(config, http)
        self.http = RedactingHttp(http, client_secrets(config))

    async def connect(self, request: ConnectRequest) -> ConnectResult:
        site = checked_site_url(self._field(request, SITE_FIELD))
        username = self._field(request, USERNAME_FIELD)
        password = self._field(request, APPLICATION_FIELD)
        root = await self._discover(site)
        link = SiteLink(site, root, username, password)
        try:
            identity, scopes = await self._identity(link)
        except ProviderCallError as error:
            if error.status_code in {HTTP_UNAUTHORIZED, HTTP_FORBIDDEN}:
                raise ProviderRejectedError(
                    "wordpress_credentials_rejected",
                    "WordPress rejected the username or application password. Create a new application password "
                    "and check that your host does not block the Authorization header.",
                ) from None
            raise
        tokens = TokenSet(
            access_token=SecretStr(password),
            scopes=scopes,
            extra={SITE_FIELD: site, ROOT_KEY: root, USERNAME_FIELD: username},
        )
        return ConnectResult((AccountDraft(identity, tokens),))

    async def refresh(self, context: AccountContext) -> TokenSet:
        return context.tokens

    async def validate(self, context: AccountContext) -> ValidationResult:
        identity, scopes = await self._identity(self._link(context))
        return ValidationResult(identity=identity, scopes=scopes)

    async def upload(
        self, context: AccountContext, handle: UploadHandle, request: PublishRequest, sink: CheckpointSink
    ) -> UploadHandle:
        return await self._assets(self._link(context), handle, request, sink)

    async def publish(self, context: AccountContext, handle: UploadHandle, request: PublishRequest) -> PublishResult:
        link = self._link(context)
        content = article_from(request)
        prepared = await self._assets(link, handle, request, None)
        media = prepared.state.get("featuredMedia")
        body = post_body(
            content,
            as_list(prepared.state.get("tagIds")),
            media if isinstance(media, int) and not isinstance(media, bool) else None,
        )
        response = await self._write(link, "wp/v2/posts", orjson.dumps(body), JSON_HEADERS)
        if not is_success(response):
            raise self._failure(response, link)
        created = as_object(parse_body(response)) or {}
        post_id = get_identifier(created, "id")
        if post_id is None:
            raise ProviderCallError(
                "WordPress accepted the post but did not say which one it is.",
                status_code=response.status_code,
                platform_code=UNREADABLE_CODE,
            )
        return PublishResult(
            external_post_id=post_id, external_url=safe_external_url(get_str(created, "link"), host_of(link.site))
        )

    async def fetch_status(self, context: AccountContext, query: StatusQuery) -> StatusResult:
        link = self._link(context)
        fields = "id,link,status,title,date_gmt,modified_gmt"
        if query.external_post_id is not None and query.external_post_id.isdigit():
            direct = await self._read(
                link, f"wp/v2/posts/{query.external_post_id}", {"context": "edit", "_fields": fields}
            )
            item = as_object(parse_body(direct)) if is_success(direct) else None
            if item is not None:
                return StatusResult(
                    PostState.PUBLISHED,
                    query.external_post_id,
                    safe_external_url(get_str(item, "link"), host_of(link.site)),
                )
        if query.title is None:
            return StatusResult(PostState.NOT_FOUND)
        listing = await self._read(
            link,
            "wp/v2/posts",
            {
                "context": "edit",
                "status": STATUS_LIST,
                "search": query.title,
                "orderby": "modified",
                "order": "desc",
                "per_page": str(LIST_SIZE),
                "_fields": fields,
            },
        )
        if not is_success(listing):
            raise self._failure(listing, link)
        for entry in as_list(parse_body(listing)):
            item = as_object(entry)
            post_id = get_identifier(item, "id") if item is not None else None
            if item is None or post_id is None or post_title(item) != query.title:
                continue
            created = parse_instant(get_str(item, "date_gmt"))
            modified = parse_instant(get_str(item, "modified_gmt"))
            if in_window(created, query) or in_window(modified, query):
                return StatusResult(
                    PostState.PUBLISHED, post_id, safe_external_url(get_str(item, "link"), host_of(link.site))
                )
        return StatusResult(PostState.NOT_FOUND)

    @staticmethod
    def _field(request: ConnectRequest, name: str) -> str:
        secret = request.credentials.get(name)
        value = secret.get_secret_value().strip() if secret is not None else ""
        if not value:
            raise ProviderRejectedError(f"wordpress_{name}_missing", f"Enter the {name.replace('_', ' ')}.")
        return value

    @staticmethod
    def _link(context: AccountContext) -> SiteLink:
        extra = context.tokens.extra
        site = checked_site_url(extra.get(SITE_FIELD, ""))
        root = extra.get(ROOT_KEY, "")
        query_keys = {name for name, _ in parse_qsl(urlsplit(root).query)}
        if not same_origin_endpoint(root, site) or query_keys - {"rest_route"}:
            raise ProviderRejectedError(
                "wordpress_rest_root_foreign", "The stored WordPress connection is not valid; connect the site again."
            )
        return SiteLink(site, root, extra.get(USERNAME_FIELD, ""), context.tokens.access_token.get_secret_value())

    async def _discover(self, site: str) -> str:
        candidates: list[str] = []
        advertised = await self._advertised_root(site)
        if advertised is not None:
            candidates.append(advertised)
        for fallback in (f"{site}/wp-json/", f"{site}/?rest_route=/"):
            if fallback not in candidates:
                candidates.append(fallback)
        for candidate in candidates:
            if await self._serves_rest_index(candidate, site):
                return candidate
        raise ProviderRejectedError(
            "wordpress_rest_unavailable",
            "The WordPress REST API did not answer at this address. Check the site address and that a security "
            "plugin or your host does not block the REST API.",
        )

    async def _advertised_root(self, site: str) -> str | None:
        response = await pinned_to_site(self.http, site).request("HEAD", f"{site}/", headers={"Accept": "text/html"})
        if is_success(response) and not stays_on_site(response.url, site):
            raise redirected_elsewhere(response.url)
        match = LINK_RELATION.search(response.headers.get("link", ""))
        if match is None:
            return None
        resolved = urljoin(f"{site}/", match.group(1).strip())
        if not same_origin_endpoint(resolved, site):
            raise ProviderRejectedError(
                "wordpress_rest_root_foreign",
                "The site advertises its REST API on a different address, which Motionile does not use.",
            )
        return resolved

    async def _serves_rest_index(self, root: str, site: str) -> bool:
        response = await pinned_to_site(self.http, site).request(
            "GET", rest_url(root, ""), headers={"Accept": "application/json"}, max_bytes=MAX_INDEX_BYTES
        )
        if is_success(response) and not stays_on_site(response.url, site):
            raise redirected_elsewhere(response.url)
        index = as_object(parse_body(response)) if is_success(response) else None
        if index is None or REST_NAMESPACE not in api_namespaces(index):
            return False
        if "authentication" in index and not index["authentication"]:
            raise ProviderRejectedError(
                "wordpress_application_passwords_unavailable",
                "Application passwords are turned off on this site. Turn them on in WordPress or allow them for "
                "your account, then try again.",
            )
        return True

    async def _identity(self, link: SiteLink) -> tuple[AccountIdentity, tuple[str, ...]]:
        response = await self._read(link, "wp/v2/users/me", {"context": "edit"})
        if not is_success(response):
            raise self._failure(response, link)
        profile = read_object(response)
        user_id = get_int(profile, "id")
        if user_id is None:
            raise ProviderRejectedError("wordpress_identity_unreadable", "WordPress did not say who this user is.")
        capabilities = get_object(profile, "capabilities")
        if capabilities is not None and capabilities.get(REQUIRED_CAPABILITY) is not True:
            raise ProviderRejectedError(
                "wordpress_cannot_edit_posts",
                "This WordPress user cannot write posts. Use an account with a role that can, such as Author.",
            )
        external_id = f"{link.site}#{user_id}"
        if len(external_id) > MAX_EXTERNAL_ID_CHARS:
            raise ProviderRejectedError("site_url_length", "The site address is too long.")
        granted = tuple(
            name for name in REPORTED_CAPABILITIES if capabilities is not None and capabilities.get(name) is True
        )
        avatars = get_object(profile, "avatar_urls") or {}
        identity = AccountIdentity(
            external_id=external_id,
            handle=get_str(profile, "slug"),
            display_name=get_str(profile, "name"),
            avatar_url=safe_external_url(get_str(avatars, "96")),
            account_type="blog",
            metadata={"siteUrl": link.site, "userId": user_id, "host": host_of(link.site)},
        )
        return identity, granted

    async def _assets(
        self, link: SiteLink, handle: UploadHandle, request: PublishRequest, sink: CheckpointSink | None
    ) -> UploadHandle:
        content = article_from(request)
        current = handle
        if "tagIds" not in current.state:
            current = with_state(current, tagIds=await self._resolve_tags(link, content.tags))
            if sink is not None:
                await sink.save(current)
        if "featuredMedia" not in current.state:
            current = with_state(current, featuredMedia=await self._upload_cover(link, request))
            if sink is not None:
                await sink.save(current)
        return UploadHandle(state=current.state, bytes_sent=current.bytes_sent, completed=True)

    async def _resolve_tags(self, link: SiteLink, names: tuple[str, ...]) -> list[JsonValue]:
        ids: list[JsonValue] = []
        for name in names[:MAX_TAGS]:
            tag_id = await self._tag_id(link, name)
            if tag_id is not None and tag_id not in ids:
                ids.append(tag_id)
        return ids

    async def _tag_id(self, link: SiteLink, name: str) -> int | None:
        found = await self._read(
            link, "wp/v2/tags", {"search": name, "per_page": str(SEARCH_PAGE), "_fields": "id,name"}
        )
        if not is_success(found):
            raise self._failure(found, link)
        for entry in as_list(parse_body(found)):
            item = as_object(entry)
            if item is None:
                continue
            listed = html.unescape(get_str(item, "name") or "")
            tag_id = get_int(item, "id")
            if listed.casefold() == name.casefold() and tag_id is not None:
                return tag_id
        created = await self._write(link, "wp/v2/tags", orjson.dumps({"name": name}), JSON_HEADERS)
        if is_success(created):
            return get_int(read_object(created), "id")
        body = body_object(created)
        if get_str(body, "code") == "term_exists":
            return get_int(get_object(body, "data") or {}, "term_id")
        if created.status_code in {HTTP_UNAUTHORIZED, HTTP_FORBIDDEN}:
            return None
        raise self._failure(created, link)

    async def _upload_cover(self, link: SiteLink, request: PublishRequest) -> int | None:
        source = request.thumbnail
        extension = image_extension(source) if source is not None else None
        if source is None or extension is None:
            return None
        data = await read_image(source, MAX_COVER_BYTES, self._fetch_signed)
        if data is None:
            return None
        response = await self._write(
            link,
            "wp/v2/media",
            data,
            {
                "Content-Type": source.content_type,
                "Content-Disposition": f'attachment; filename="cover.{extension}"',
            },
        )
        if is_success(response):
            return get_int(as_object(parse_body(response)) or {}, "id")
        if response.status_code in COVER_SKIP_STATUSES:
            return None
        raise self._failure(response, link)

    async def _fetch_signed(self, url: str, max_bytes: int) -> bytes | None:
        try:
            response = await self.http.request("GET", url, max_bytes=max_bytes)
        except ResponseTooLargeError:
            return None
        return response.content if is_success(response) else None

    async def _read(self, link: SiteLink, route: str, params: Mapping[str, str] | None = None) -> SafeResponse:
        return await self._send(link, Outgoing("GET", rest_url(link.root, route, params)))

    async def _write(self, link: SiteLink, route: str, body: bytes, headers: Mapping[str, str]) -> SafeResponse:
        return await self._send(link, Outgoing("POST", rest_url(link.root, route), body, headers))

    async def _send(self, link: SiteLink, outgoing: Outgoing) -> SafeResponse:
        response = await pinned_to_site(self.http, link.site).request(
            outgoing.method,
            outgoing.url,
            headers={"Authorization": link.authorization, "Accept": "application/json", **outgoing.headers},
            content=outgoing.body,
        )
        if not stays_on_site(response.url, link.site):
            raise redirected_elsewhere(response.url)
        return response

    @staticmethod
    def _failure(response: SafeResponse, link: SiteLink) -> ProviderCallError:
        body = body_object(response)
        return failure(response, link.secrets, message=get_str(body, "message"), platform_code=get_str(body, "code"))
