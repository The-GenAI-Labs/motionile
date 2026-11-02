from dataclasses import replace
from datetime import datetime, timedelta
from typing import Final
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError
from pydantic.alias_generators import to_camel

from motionile.core.clock import Clock
from motionile.core.http.safe_client import SafeResponse
from motionile.modules.publishing.providers.base import (
    AuthorizationRequest,
    ClientCredentials,
    ConnectRequest,
    ProviderConfig,
    ProviderHttp,
    TokenSet,
)
from motionile.modules.publishing.providers.errors import (
    ClassifiedError,
    ErrorClass,
    ProviderCallError,
    ProviderRejectedError,
    failure_from_response,
    safe_message,
)

AUTHORIZE_URL: Final = "https://accounts.google.com/o/oauth2/v2/auth"
EXCHANGE_URL: Final = "https://oauth2.googleapis.com/token"
REVOKE_URL: Final = "https://oauth2.googleapis.com/revoke"
OAUTH_HOSTS: Final = ("accounts.google.com", "oauth2.googleapis.com")
GOOGLE_API_HOST_PATTERN: Final = "*.googleapis.com"
QUOTA_RESET_ZONE: Final = ZoneInfo("America/Los_Angeles")
MAX_TOKEN_LIFETIME: Final = timedelta(days=1)
DEFAULT_TOKEN_LIFETIME_SECONDS: Final = 3600
HTTP_OK: Final = 200


class GoogleModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore", frozen=True)


class ErrorItem(GoogleModel):
    reason: str | None = None
    message: str | None = None


class ErrorDetail(GoogleModel):
    reason: str | None = None


class ErrorBody(GoogleModel):
    code: int | None = None
    message: str | None = None
    status: str | None = None
    errors: list[ErrorItem] = Field(default_factory=list[ErrorItem])
    details: list[ErrorDetail] = Field(default_factory=list[ErrorDetail])


class ErrorEnvelope(GoogleModel):
    error: ErrorBody | str | None = None
    error_description: str | None = None


class TokenResponse(GoogleModel):
    access_token: str
    expires_in: int | None = None
    refresh_token: str | None = None
    scope: str | None = None
    token_type: str | None = None


def require_client(config: ProviderConfig) -> ClientCredentials:
    if config.client is None:
        raise ProviderRejectedError("platform_not_configured", "The platform application is not configured.")
    return config.client


def parse_model[ModelT: BaseModel](response: SafeResponse, model: type[ModelT]) -> ModelT:
    try:
        return model.model_validate_json(response.content)
    except ValidationError:
        raise ProviderCallError("The platform answer could not be understood.") from None


def platform_code_of(envelope: ErrorEnvelope) -> str | None:
    error = envelope.error
    if isinstance(error, str):
        return error
    if error is None:
        return None
    for item in error.errors:
        if item.reason:
            return item.reason
    for detail in error.details:
        if detail.reason:
            return detail.reason
    return error.status


def message_of(envelope: ErrorEnvelope) -> str | None:
    error = envelope.error
    if isinstance(error, str):
        return envelope.error_description or error
    if error is not None and error.message:
        return error.message
    return envelope.error_description


def error_from_response(response: SafeResponse) -> ProviderCallError:
    try:
        envelope = ErrorEnvelope.model_validate_json(response.content)
    except ValidationError:
        return failure_from_response(response)
    message = message_of(envelope)
    return failure_from_response(
        response, platform_code=platform_code_of(envelope), message=safe_message(message) if message else None
    )


def invalid_request(reason: str, message: str) -> ProviderCallError:
    return ProviderCallError(message, status_code=400, platform_code=reason)


def bearer(tokens: TokenSet) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens.access_token.get_secret_value()}"}


def authorization_url(
    config: ProviderConfig, request: AuthorizationRequest, *, include_granted_scopes: bool = False
) -> str:
    client = require_client(config)
    query = {
        "client_id": client.client_id,
        "redirect_uri": request.redirect_uri,
        "response_type": "code",
        "scope": " ".join(request.scopes),
        "access_type": "offline",
        "prompt": "consent",
        "state": request.state,
    }
    if include_granted_scopes:
        query["include_granted_scopes"] = "true"
    if request.code_challenge is not None:
        query["code_challenge"] = request.code_challenge
        query["code_challenge_method"] = "S256"
    return f"{AUTHORIZE_URL}?{urlencode(query)}"


def split_scopes(value: str | None) -> tuple[str, ...]:
    return tuple(value.split()) if value else ()


def verify_scopes(
    granted: tuple[str, ...], expected: tuple[str, ...], *, missing_code: str, unexpected_code: str
) -> None:
    granted_set = set(granted)
    expected_set = set(expected)
    if not expected_set <= granted_set:
        raise ProviderRejectedError(missing_code, "The connection did not grant every permission Motionile needs.")
    if granted_set != expected_set:
        raise ProviderRejectedError(unexpected_code, "The connection granted permissions Motionile did not request.")


def tokens_from(
    payload: TokenResponse, *, now: datetime, fallback_refresh: SecretStr | None, fallback_scopes: tuple[str, ...] = ()
) -> TokenSet:
    lifetime = timedelta(seconds=payload.expires_in or DEFAULT_TOKEN_LIFETIME_SECONDS)
    refresh_token = SecretStr(payload.refresh_token) if payload.refresh_token else fallback_refresh
    return TokenSet(
        access_token=SecretStr(payload.access_token),
        refresh_token=refresh_token,
        expires_at=now + min(lifetime, MAX_TOKEN_LIFETIME),
        scopes=split_scopes(payload.scope) or fallback_scopes,
    )


async def exchange_code(http: ProviderHttp, config: ProviderConfig, request: ConnectRequest, clock: Clock) -> TokenSet:
    client = require_client(config)
    if request.code is None or request.redirect_uri is None:
        raise ProviderRejectedError("authorization_denied", "The platform did not grant access.")
    form = {
        "grant_type": "authorization_code",
        "code": request.code,
        "redirect_uri": request.redirect_uri,
        "client_id": client.client_id,
        "client_secret": client.client_secret.get_secret_value(),
    }
    if request.code_verifier is not None:
        form["code_verifier"] = request.code_verifier.get_secret_value()
    response = await http.post_form(EXCHANGE_URL, form)
    if response.status_code != HTTP_OK:
        raise error_from_response(response)
    return tokens_from(parse_model(response, TokenResponse), now=clock.now(), fallback_refresh=None)


async def refresh_tokens(http: ProviderHttp, config: ProviderConfig, previous: TokenSet, clock: Clock) -> TokenSet:
    client = require_client(config)
    if previous.refresh_token is None:
        raise ProviderCallError("The connection has no refresh token.", status_code=400, platform_code="invalid_grant")
    response = await http.post_form(
        EXCHANGE_URL,
        {
            "grant_type": "refresh_token",
            "refresh_token": previous.refresh_token.get_secret_value(),
            "client_id": client.client_id,
            "client_secret": client.client_secret.get_secret_value(),
        },
    )
    if response.status_code != HTTP_OK:
        raise error_from_response(response)
    return tokens_from(
        parse_model(response, TokenResponse),
        now=clock.now(),
        fallback_refresh=previous.refresh_token,
        fallback_scopes=previous.scopes,
    )


async def revoke_token(http: ProviderHttp, tokens: TokenSet) -> None:
    token = tokens.refresh_token or tokens.access_token
    response = await http.post_form(REVOKE_URL, {"token": token.get_secret_value()})
    if response.status_code != HTTP_OK:
        raise error_from_response(response)


def next_quota_reset(now: datetime) -> datetime:
    local = now.astimezone(QUOTA_RESET_ZONE)
    return (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)


def wait_until_quota_reset(now: datetime) -> timedelta:
    return max(next_quota_reset(now) - now, timedelta(minutes=1))


def with_retry_after(classified: ClassifiedError, wait: timedelta) -> ClassifiedError:
    if classified.error_class is not ErrorClass.RATE_LIMITED:
        return classified
    return replace(classified, retry_after=wait)
