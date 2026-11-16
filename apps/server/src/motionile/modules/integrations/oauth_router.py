from typing import Annotated, Final

from fastapi import APIRouter, Depends, Path, Query, Request, Response, status
from fastapi.responses import RedirectResponse

from motionile.core.errors import problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.modules.audit import context_from_request
from motionile.modules.auth import enforce_csrf
from motionile.modules.integrations.dependencies import (
    AuthorizationServerDep,
    IntegrationsSessionDep,
    IntegrationsUserIdDep,
)
from motionile.modules.integrations.http import (
    NO_STORE,
    OAuthProtocolRoute,
    client_credentials,
    form_body_schema,
    read_form,
    read_json,
)
from motionile.modules.integrations.oauth_schemas import (
    AuthorizationServerMetadata,
    ClientRegistrationResponse,
    OAuthErrorResponse,
    RevocationResponse,
    TokenResponse,
)
from motionile.modules.integrations.oauth_server import AuthorizationQuery
from motionile.modules.integrations.schemas import ConsentApproveRequest, ConsentRedirectView, ConsentRequestView

AUTHORIZE_PARAMETERS: Final = (
    "client_id",
    "redirect_uri",
    "response_type",
    "code_challenge",
    "code_challenge_method",
    "resource",
    "scope",
    "state",
)
METADATA_CACHE: Final = {"Cache-Control": "public, max-age=300"}
OAUTH_ERRORS: Final[dict[int | str, dict[str, object]]] = {
    status.HTTP_400_BAD_REQUEST: {"model": OAuthErrorResponse, "description": "OAuth error"},
    status.HTTP_401_UNAUTHORIZED: {"model": OAuthErrorResponse, "description": "Client authentication failed"},
}
RequestIdPath = Annotated[str, Path(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]

oauth_discovery_router = APIRouter(tags=["oauth"])
oauth_router = APIRouter(prefix="/oauth", tags=["oauth"], route_class=OAuthProtocolRoute)
oauth_consent_router = APIRouter(
    prefix="/oauth/requests",
    tags=["oauth"],
    dependencies=[Depends(enforce_csrf), Depends(rate_limit("api.default"))],
    responses=problem_responses(401, 403, 404, 422),
)


@oauth_discovery_router.get(
    "/.well-known/oauth-authorization-server",
    response_model=AuthorizationServerMetadata,
    status_code=status.HTTP_200_OK,
    summary="Read the OAuth 2.1 authorization server metadata (RFC 8414) for MCP clients",
    dependencies=[Depends(rate_limit("oauth.metadata"))],
)
async def read_authorization_server_metadata(
    response: Response, server: AuthorizationServerDep
) -> AuthorizationServerMetadata:
    response.headers.update(METADATA_CACHE)
    return server.metadata()


@oauth_router.get(
    "/authorize",
    response_class=RedirectResponse,
    response_model=None,
    status_code=status.HTTP_302_FOUND,
    summary="Start an MCP client authorization; redirects to the consent page or back to the client with an error",
    dependencies=[Depends(rate_limit("oauth.authorize"))],
    responses={status.HTTP_302_FOUND: {"description": "Redirect to the consent page or to the client"}},
)
async def authorize(  # noqa: PLR0913
    request: Request,
    server: AuthorizationServerDep,
    *,
    client_id: Annotated[str | None, Query()] = None,
    redirect_uri: Annotated[str | None, Query()] = None,
    response_type: Annotated[str | None, Query()] = None,
    code_challenge: Annotated[str | None, Query()] = None,
    code_challenge_method: Annotated[str | None, Query()] = None,
    resource: Annotated[str | None, Query()] = None,
    scope: Annotated[str | None, Query()] = None,
    state: Annotated[str | None, Query()] = None,
) -> RedirectResponse:
    duplicated = frozenset(name for name in AUTHORIZE_PARAMETERS if len(request.query_params.getlist(name)) > 1)
    location = await server.authorize(
        AuthorizationQuery(
            client_id=client_id,
            redirect_uri=redirect_uri,
            response_type=response_type,
            code_challenge=code_challenge,
            code_challenge_method=code_challenge_method,
            resource=resource,
            scope=scope,
            state=state,
            duplicated=duplicated,
        )
    )
    return RedirectResponse(location, status_code=status.HTTP_302_FOUND, headers=NO_STORE)


@oauth_router.post(
    "/token",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Exchange an authorization code or rotate a refresh token for MCP access tokens",
    dependencies=[Depends(rate_limit("oauth.token"))],
    responses=OAUTH_ERRORS,
    openapi_extra=form_body_schema(
        ["grant_type"],
        {
            "grant_type": "authorization_code or refresh_token",
            "code": "The authorization code",
            "redirect_uri": "The redirect URI used in the authorization request",
            "code_verifier": "The PKCE verifier",
            "resource": "The MCP server URL (RFC 8707)",
            "refresh_token": "The refresh token to rotate",
            "scope": "Optional narrower scope on refresh",
            "client_id": "The client ID for public clients and client_secret_post",
            "client_secret": "The client secret for client_secret_post",
            "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer for private_key_jwt",
            "client_assertion": "The signed client assertion (RFC 7523) for private_key_jwt",
        },
    ),
)
async def exchange_token(request: Request, response: Response, server: AuthorizationServerDep) -> TokenResponse:
    form = await read_form(request)
    response.headers.update(NO_STORE)
    return await server.token(form, client_credentials(request, form))


@oauth_router.post(
    "/revoke",
    response_model=RevocationResponse,
    status_code=status.HTTP_200_OK,
    summary="Revoke an MCP refresh or access token (RFC 7009)",
    dependencies=[Depends(rate_limit("oauth.revoke"))],
    responses=OAUTH_ERRORS,
    openapi_extra=form_body_schema(
        ["token"],
        {
            "token": "The token to revoke",
            "token_type_hint": "access_token or refresh_token",
            "client_id": "The client ID for public clients and client_secret_post",
            "client_secret": "The client secret for client_secret_post",
            "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer for private_key_jwt",
            "client_assertion": "The signed client assertion (RFC 7523) for private_key_jwt",
        },
    ),
)
async def revoke_token(request: Request, response: Response, server: AuthorizationServerDep) -> RevocationResponse:
    form = await read_form(request)
    response.headers.update(NO_STORE)
    await server.revoke(form, client_credentials(request, form))
    return RevocationResponse()


@oauth_router.post(
    "/register",
    response_model=ClientRegistrationResponse,
    response_model_exclude_none=True,
    status_code=status.HTTP_201_CREATED,
    summary="Register an MCP client dynamically (RFC 7591)",
    dependencies=[Depends(rate_limit("oauth.register"))],
    responses={status.HTTP_400_BAD_REQUEST: {"model": OAuthErrorResponse, "description": "Invalid client metadata"}},
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": {"type": "object", "required": ["redirect_uris"]}}},
        }
    },
)
async def register_client(
    request: Request, response: Response, server: AuthorizationServerDep
) -> ClientRegistrationResponse:
    payload = await read_json(request)
    client = request.client
    registered = await server.register(payload, client.host if client is not None else None)
    response.headers.update(NO_STORE)
    return registered


@oauth_consent_router.get(
    "/{request_id}",
    response_model=ConsentRequestView,
    status_code=status.HTTP_200_OK,
    summary="Read a pending MCP authorization request for the consent page",
)
async def read_consent_request(
    request_id: RequestIdPath, user_id: IntegrationsUserIdDep, server: AuthorizationServerDep
) -> ConsentRequestView:
    return await server.consent(user_id, request_id)


@oauth_consent_router.post(
    "/{request_id}/approve",
    response_model=ConsentRedirectView,
    status_code=status.HTTP_200_OK,
    summary="Approve an MCP authorization request with the chosen scopes and daily credit limit",
    dependencies=[Depends(rate_limit("integrations.write"))],
    responses=problem_responses(403, 409),
)
async def approve_consent_request(
    request_id: RequestIdPath,
    body: ConsentApproveRequest,
    request: Request,
    owner: IntegrationsSessionDep,
    server: AuthorizationServerDep,
) -> ConsentRedirectView:
    return await server.approve(
        owner.user_id, request_id, body, context_from_request(request), family_id=owner.family_id
    )


@oauth_consent_router.post(
    "/{request_id}/deny",
    response_model=ConsentRedirectView,
    status_code=status.HTTP_200_OK,
    summary="Deny an MCP authorization request",
    dependencies=[Depends(rate_limit("integrations.write"))],
)
async def deny_consent_request(
    request_id: RequestIdPath, request: Request, user_id: IntegrationsUserIdDep, server: AuthorizationServerDep
) -> ConsentRedirectView:
    return await server.deny(user_id, request_id, context_from_request(request))
