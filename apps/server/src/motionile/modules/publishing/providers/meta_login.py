from dataclasses import dataclass
from typing import Final
from urllib.parse import urlencode

from pydantic import Field, SecretStr

from motionile.modules.publishing.providers.base import (
    AuthorizationRequest,
    ClientCredentials,
    ConnectRequest,
    ProviderConfig,
    ProviderHttp,
)
from motionile.modules.publishing.providers.errors import ProviderRejectedError
from motionile.modules.publishing.providers.graph import (
    MAX_LIST_PAGES,
    GraphClient,
    GraphModel,
    ObjectId,
    Paging,
    TokenResponse,
)

GRAPH_ORIGIN: Final = "https://graph.facebook.com"
DEFAULT_GRAPH_VERSION: Final = "v26.0"
DIALOG_ORIGIN: Final = "https://www.facebook.com"
PAGE_LIST_SIZE: Final = "100"
CREATE_CONTENT_TASK: Final = "CREATE_CONTENT"
GRANTED: Final = "granted"
PAGE_FIELDS: Final = "id,name,access_token,category,tasks,picture{url}"
PAGE_FIELDS_WITH_INSTAGRAM: Final = f"{PAGE_FIELDS},instagram_business_account{{id,username,name,profile_picture_url}}"


class PictureData(GraphModel):
    url: str | None = None


class Picture(GraphModel):
    data: PictureData | None = None


class InstagramAccount(GraphModel):
    id: str
    username: str | None = None
    name: str | None = None
    profile_picture_url: str | None = None


class PageEntry(GraphModel):
    id: str
    name: str | None = None
    access_token: SecretStr | None = None
    category: str | None = None
    tasks: list[str] = Field(default_factory=list[str])
    picture: Picture | None = None
    instagram_business_account: InstagramAccount | None = None

    def can_create_content(self) -> bool:
        return not self.tasks or CREATE_CONTENT_TASK in self.tasks

    def picture_url(self) -> str | None:
        return self.picture.data.url if self.picture is not None and self.picture.data is not None else None


class PageList(GraphModel):
    data: list[PageEntry] = Field(default_factory=list[PageEntry])
    paging: Paging | None = None


class Permission(GraphModel):
    permission: str
    status: str


class PermissionList(GraphModel):
    data: list[Permission] = Field(default_factory=list[Permission])


@dataclass(frozen=True, slots=True)
class FacebookLogin:
    user_token: SecretStr
    user_id: str
    granted: tuple[str, ...]


def graph_version(config: ProviderConfig) -> str:
    return config.api_version or DEFAULT_GRAPH_VERSION


def graph_base(config: ProviderConfig) -> str:
    return f"{GRAPH_ORIGIN}/{graph_version(config)}"


def require_client(config: ProviderConfig) -> ClientCredentials:
    if config.client is None:
        raise ProviderRejectedError("platform_not_configured", "This platform is not configured.")
    return config.client


def facebook_authorization_url(config: ProviderConfig, request: AuthorizationRequest) -> str:
    parameters = {
        "client_id": require_client(config).client_id,
        "redirect_uri": request.redirect_uri,
        "state": request.state,
        "response_type": "code",
    }
    if config.login_config_id:
        parameters["config_id"] = config.login_config_id
    else:
        parameters["scope"] = ",".join(request.scopes)
    return f"{DIALOG_ORIGIN}/{graph_version(config)}/dialog/oauth?{urlencode(parameters)}"


def authorization_inputs(request: ConnectRequest) -> tuple[str, str]:
    if not request.code or request.redirect_uri is None:
        raise ProviderRejectedError("authorization_denied", "The platform did not return an authorization code.")
    return request.code.removesuffix("#_"), request.redirect_uri


async def facebook_login(http: ProviderHttp, config: ProviderConfig, request: ConnectRequest) -> FacebookLogin:
    client = require_client(config)
    code, redirect_uri = authorization_inputs(request)
    graph = GraphClient(http, graph_base(config))
    short = await graph.post(
        "oauth/access_token",
        TokenResponse,
        {
            "client_id": client.client_id,
            "redirect_uri": redirect_uri,
            "client_secret": client.client_secret.get_secret_value(),
            "code": code,
        },
    )
    long_lived = await graph.post(
        "oauth/access_token",
        TokenResponse,
        {
            "grant_type": "fb_exchange_token",
            "client_id": client.client_id,
            "client_secret": client.client_secret.get_secret_value(),
            "fb_exchange_token": short.access_token.get_secret_value(),
        },
    )
    signed_in = graph.with_token(long_lived.access_token)
    me = await signed_in.get("me", ObjectId, {"fields": "id"})
    permissions = await signed_in.get("me/permissions", PermissionList)
    granted = tuple(item.permission for item in permissions.data if item.status == GRANTED)
    missing = [scope for scope in request.scopes if scope not in granted]
    if missing:
        raise ProviderRejectedError(
            "permissions_missing",
            f"Facebook did not grant {', '.join(missing)}. Connect again and allow every permission asked for.",
        )
    return FacebookLogin(long_lived.access_token, me.id, tuple(scope for scope in granted if scope in request.scopes))


async def list_pages(
    http: ProviderHttp, config: ProviderConfig, login: FacebookLogin, *, fields: str
) -> list[PageEntry]:
    graph = GraphClient(http, graph_base(config), login.user_token)
    pages: list[PageEntry] = []
    after: str | None = None
    for _ in range(MAX_LIST_PAGES):
        values = {"fields": fields, "limit": PAGE_LIST_SIZE}
        if after is not None:
            values["after"] = after
        batch = await graph.get("me/accounts", PageList, values)
        pages.extend(batch.data)
        after = batch.paging.next_cursor() if batch.paging is not None else None
        if after is None:
            break
    return pages
