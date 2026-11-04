import re
from datetime import timedelta
from urllib.parse import urlsplit

import orjson
from pydantic import SecretStr

from motionile.core.clock import Clock, SystemClock
from motionile.modules.publishing.domain import ConnectionKind, Platform
from motionile.modules.publishing.providers.article_content import (
    ArticleContent,
    EmbedStyle,
    article_from,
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
    failure,
    get_identifier,
    get_list,
    get_object,
    get_str,
    in_window,
    is_success,
    parse_instant,
    read_object,
    redact,
)
from motionile.modules.publishing.providers.redaction import RedactingHttp, client_secrets
from motionile.modules.publishing.providers.registry import provider_registry

HASHNODE_HOST = "gql-beta.hashnode.com"
ENDPOINT = f"https://{HASHNODE_HOST}/"
MAX_BODY_BYTES = 100_000
MAX_TAGS = 15
MAX_TAG_NAME_CHARS = 50
LIST_SIZE = 20
CACHE_DELAY = timedelta(seconds=30)
OBJECT_ID = re.compile(r"^[0-9a-fA-F]{24}$")
PRO_MENTION = re.compile(r"\b(?:pro|plan|upgrade|subscription|paid)\b", re.IGNORECASE)
TAG_SLUG_SEPARATORS = re.compile(r"[^a-z0-9]+")
KEY_FIELD = "api_key"
PUBLICATION_FIELD = "publication_id"
PRO_REQUIRED_CODE = "hashnode_pro_required"
PRO_REQUIRED_MESSAGE = (
    "Hashnode only allows publishing through its API for publications on a Pro plan. Upgrade the publication to Pro "
    "on Hashnode, then connect it again."
)
KEY_HELP = (
    "In Hashnode open Account Settings, then Developer, choose Generate New Token and paste it here. The token "
    "acts as your account, so keep it private and revoke it there at any time."
)
KEY_HELP_URL = "https://hashnode.com/settings/developer"
PUBLICATION_HELP = (
    "Optional when your account owns exactly one publication. Otherwise paste the ID of the publication to publish "
    "to; the connection error lists the IDs of the publications we found."
)
PROFILE_QUERY = (
    "query { me { id username name profilePicture "
    f"publications(first: {LIST_SIZE}) {{ edges {{ node {{ id title url }} }} }} }} }}"
)
PUBLICATION_QUERY = "query($id: ObjectId!) { publication(id: $id) { id title url } }"
RECENT_QUERY = (
    "query($id: ObjectId!) { publication(id: $id) { "
    f"posts(first: {LIST_SIZE}) {{ edges {{ node {{ id title url publishedAt canonicalUrl }} }} }} "
    f"drafts(first: {LIST_SIZE}) {{ edges {{ node {{ id title updatedAt }} }} }} }} }}"
)
PUBLISH_MUTATION = "mutation($input: PublishPostInput!) { publishPost(input: $input) { post { id slug url title } } }"
DRAFT_MUTATION = "mutation($input: CreateDraftInput!) { createDraft(input: $input) { draft { id slug title } } }"


def tag_slug(tag: str) -> str:
    return TAG_SLUG_SEPARATORS.sub("-", tag.lower()).strip("-")


def hashnode_tags(tags: tuple[str, ...]) -> list[JsonValue]:
    seen: set[str] = set()
    cleaned: list[JsonValue] = []
    for tag in tags:
        slug = tag_slug(tag)
        if slug and slug not in seen:
            seen.add(slug)
            cleaned.append({"slug": slug, "name": tag[:MAX_TAG_NAME_CHARS]})
    return cleaned[:MAX_TAGS]


def embed_block(content: ArticleContent) -> str | None:
    if content.embed_url is None:
        return None
    video_id = youtube_video_id(content.embed_url)
    if content.embed_style is EmbedStyle.NATIVE and video_id is not None:
        return f"%[{youtube_watch_url(video_id)}]"
    safe_url = content.embed_url.replace("(", "%28").replace(")", "%29")
    return f"[Watch the video]({safe_url})"


def post_input(content: ArticleContent, publication_id: str) -> JsonObject:
    parts = [part for part in (embed_block(content), content.require_markdown()) if part]
    values: JsonObject = {
        "publicationId": publication_id,
        "title": content.title,
        "contentMarkdown": "\n\n".join(parts),
    }
    tags = hashnode_tags(content.tags)
    if tags:
        values["tags"] = tags
    if content.canonical_url is not None:
        values["originalArticleURL"] = content.canonical_url
    if content.cover_url is not None:
        if content.publish:
            values["coverImage"] = content.cover_url
        else:
            values["coverImageOptions"] = {"coverImageURL": content.cover_url}
    return values


def nodes_of(connection: JsonObject | None) -> list[JsonObject]:
    if connection is None:
        return []
    found: list[JsonObject] = []
    for edge in get_list(connection, "edges"):
        edge_object = as_object(edge)
        node = get_object(edge_object, "node") if edge_object is not None else None
        if node is not None:
            found.append(node)
    return found


def first_error(body: JsonObject) -> JsonObject | None:
    errors = get_list(body, "errors")
    return as_object(errors[0]) if errors else None


@provider_registry.register
class HashnodeProvider(PublisherProvider):
    descriptor = ProviderDescriptor(
        platform=Platform.HASHNODE,
        kind=ConnectionKind.API_KEY,
        allowed_hosts=(HASHNODE_HOST,),
        credential_fields=(
            CredentialField(KEY_FIELD, "Hashnode access token", max_length=256, help=KEY_HELP, help_url=KEY_HELP_URL),
            CredentialField(
                PUBLICATION_FIELD,
                "Publication ID",
                secret=False,
                required=False,
                max_length=64,
                help=PUBLICATION_HELP,
            ),
        ),
    )
    error_rules = (
        UNREADABLE_RULE,
        ErrorRule(ErrorClass.AUTH, "hashnode_unauthenticated", platform_codes=frozenset({"UNAUTHENTICATED"})),
        ErrorRule(ErrorClass.REJECTED, "hashnode_forbidden", platform_codes=frozenset({"FORBIDDEN"})),
        ErrorRule(ErrorClass.VALIDATION, "hashnode_not_found", platform_codes=frozenset({"NOT_FOUND"})),
        ErrorRule(ErrorClass.VALIDATION, "hashnode_invalid_input", platform_codes=frozenset({"BAD_USER_INPUT"})),
        ErrorRule(ErrorClass.TRANSIENT, "hashnode_internal_error", platform_codes=frozenset({"INTERNAL_SERVER_ERROR"})),
        ErrorRule(ErrorClass.VALIDATION, "hashnode_body_too_large", platform_codes=frozenset({"BODY_TOO_LARGE"})),
    )

    def __init__(self, config: ProviderConfig, http: ProviderHttp, clock: Clock | None = None) -> None:
        super().__init__(config, http)
        self.http = RedactingHttp(http, client_secrets(config))
        self.clock: Clock = clock or SystemClock()

    async def connect(self, request: ConnectRequest) -> ConnectResult:
        secret = request.credentials.get(KEY_FIELD)
        token = secret.get_secret_value().strip() if secret is not None else ""
        if not token:
            raise ProviderRejectedError("hashnode_token_missing", "Enter the Hashnode access token.")
        chosen = request.credentials.get(PUBLICATION_FIELD)
        requested = chosen.get_secret_value().strip() if chosen is not None else ""
        if requested and not OBJECT_ID.fullmatch(requested):
            raise ProviderRejectedError(
                "hashnode_publication_invalid", "The publication ID must be 24 hexadecimal characters."
            )
        profile = await self._profile(token)
        publications = nodes_of(get_object(get_object(profile, "me") or {}, "publications"))
        publication_id = self._choose(publications, requested)
        identity = await self._identity(token, publication_id, get_object(profile, "me") or {})
        tokens = TokenSet(access_token=SecretStr(token), extra={PUBLICATION_FIELD: publication_id})
        return ConnectResult((AccountDraft(identity, tokens),))

    async def refresh(self, context: AccountContext) -> TokenSet:
        return context.tokens

    async def validate(self, context: AccountContext) -> ValidationResult:
        token = self._token(context)
        identity = await self._identity(token, self._publication_id(context), {})
        return ValidationResult(identity=identity)

    async def publish(self, context: AccountContext, handle: UploadHandle, request: PublishRequest) -> PublishResult:
        del handle
        token = self._token(context)
        content = article_from(request, default_style=EmbedStyle.LINK)
        values = post_input(content, self._publication_id(context))
        if content.publish:
            data = await self._graphql(token, PUBLISH_MUTATION, {"input": values})
            created = get_object(get_object(data, "publishPost") or {}, "post")
            url = safe_external_url(get_str(created, "url")) if created is not None else None
        else:
            data = await self._graphql(token, DRAFT_MUTATION, {"input": values})
            created = get_object(get_object(data, "createDraft") or {}, "draft")
            url = None
        post_id = get_identifier(created, "id") if created is not None else None
        if post_id is None:
            raise ProviderCallError(
                "Hashnode accepted the article but did not say which one it is.",
                status_code=200,
                platform_code=UNREADABLE_CODE,
            )
        return PublishResult(external_post_id=post_id, external_url=url)

    async def fetch_status(self, context: AccountContext, query: StatusQuery) -> StatusResult:
        data = await self._graphql(self._token(context), RECENT_QUERY, {"id": self._publication_id(context)})
        publication = get_object(data, "publication") or {}
        for post in nodes_of(get_object(publication, "posts")):
            post_id = get_identifier(post, "id")
            if post_id is not None and self._matches(post, query, "publishedAt"):
                return StatusResult(
                    PostState.PUBLISHED, external_post_id=post_id, external_url=safe_external_url(get_str(post, "url"))
                )
        for draft in nodes_of(get_object(publication, "drafts")):
            draft_id = get_identifier(draft, "id")
            if draft_id is not None and self._matches(draft, query, "updatedAt"):
                return StatusResult(PostState.PUBLISHED, external_post_id=draft_id)
        if self.clock.now() < query.window_end + CACHE_DELAY:
            return StatusResult(PostState.PROCESSING, detail="hashnode_cache_window")
        return StatusResult(PostState.NOT_FOUND)

    @staticmethod
    def _matches(node: JsonObject, query: StatusQuery, time_field: str) -> bool:
        if query.external_post_id is not None and get_identifier(node, "id") == query.external_post_id:
            return True
        same_title = query.title is not None and get_str(node, "title") == query.title
        return same_title and in_window(parse_instant(get_str(node, time_field)), query)

    async def _profile(self, token: str) -> JsonObject:
        try:
            data = await self._graphql(token, PROFILE_QUERY, {})
        except ProviderCallError as error:
            if error.platform_code == "UNAUTHENTICATED":
                raise self._token_rejected() from None
            raise
        if get_object(data, "me") is None:
            raise self._token_rejected()
        return data

    @staticmethod
    def _token_rejected() -> ProviderRejectedError:
        return ProviderRejectedError(
            "hashnode_token_rejected", "Hashnode rejected the access token. Generate a new token and try again."
        )

    @staticmethod
    def _choose(publications: list[JsonObject], requested: str) -> str:
        if requested:
            return requested.lower()
        if not publications:
            raise ProviderRejectedError(
                "hashnode_no_publication",
                "This Hashnode account owns no publication. Create one or enter the ID of a publication you can edit.",
            )
        if len(publications) > 1:
            listing = ", ".join(
                f"{get_str(item, 'title') or 'Untitled'} ({get_str(item, 'id') or '?'})" for item in publications
            )
            raise ProviderRejectedError(
                "hashnode_publication_required",
                f"This account has several publications. Enter the ID of one of them: {listing}"[:300],
            )
        only = get_identifier(publications[0], "id")
        if only is None:
            raise ProviderRejectedError("hashnode_no_publication", "Hashnode did not return a usable publication.")
        return only

    async def _identity(self, token: str, publication_id: str, profile: JsonObject) -> AccountIdentity:
        try:
            data = await self._graphql(token, PUBLICATION_QUERY, {"id": publication_id}, assume_pro=True)
        except ProviderCallError as error:
            if error.platform_code == "NOT_FOUND":
                raise ProviderRejectedError(
                    "hashnode_publication_not_found", "Hashnode does not know a publication with this ID."
                ) from None
            raise
        publication = get_object(data, "publication")
        if publication is None:
            raise ProviderRejectedError(
                "hashnode_publication_not_found", "Hashnode does not know a publication with this ID."
            )
        site = safe_external_url(get_str(publication, "url"))
        return AccountIdentity(
            external_id=publication_id,
            handle=(urlsplit(site).hostname if site else None),
            display_name=get_str(publication, "title"),
            avatar_url=safe_external_url(get_str(profile, "profilePicture")),
            account_type="blog",
            metadata={"publicationId": publication_id, **({"publicationUrl": site} if site else {})},
        )

    async def _graphql(self, token: str, query: str, variables: JsonObject, *, assume_pro: bool = False) -> JsonObject:
        payload = orjson.dumps({"query": query, "variables": variables})
        if len(payload) > MAX_BODY_BYTES:
            raise ProviderCallError(
                "The article is too large for Hashnode, which accepts requests of at most 100 KB.",
                status_code=413,
                platform_code="BODY_TOO_LARGE",
            )
        response = await self.http.request(
            "POST",
            ENDPOINT,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            content=payload,
        )
        if not is_success(response):
            raise failure(response, (token,))
        body = read_object(response)
        error = first_error(body)
        if error is not None:
            raise self._graphql_failure(response.status_code, error, token, assume_pro=assume_pro)
        return get_object(body, "data") or {}

    @staticmethod
    def _graphql_failure(
        status_code: int, error: JsonObject, token: str, *, assume_pro: bool
    ) -> ProviderRejectedError | ProviderCallError:
        code = get_str(get_object(error, "extensions") or {}, "code")
        message = redact(get_str(error, "message") or "Hashnode reported an error.", (token,))
        if code == "FORBIDDEN" and (assume_pro or PRO_MENTION.search(message)):
            return ProviderRejectedError(PRO_REQUIRED_CODE, PRO_REQUIRED_MESSAGE)
        return ProviderCallError(message, status_code=status_code, platform_code=code)

    @staticmethod
    def _token(context: AccountContext) -> str:
        return context.tokens.access_token.get_secret_value()

    @staticmethod
    def _publication_id(context: AccountContext) -> str:
        publication_id = context.tokens.extra.get(PUBLICATION_FIELD) or context.external_account_id
        if not OBJECT_ID.fullmatch(publication_id):
            raise ProviderRejectedError(
                "hashnode_publication_invalid", "The stored publication is not valid; connect the publication again."
            )
        return publication_id
