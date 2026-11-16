import base64
import binascii
from collections.abc import Callable, Coroutine
from typing import Any, Final
from urllib.parse import parse_qsl, unquote_plus

import jwt
import orjson
from fastapi import Request, Response
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from motionile.modules.integrations.client_assertions import JWT_BEARER_ASSERTION, MAX_ASSERTION_LENGTH
from motionile.modules.integrations.exceptions import InvalidClientError, OAuthProtocolError
from motionile.modules.integrations.oauth_schemas import OAuthErrorResponse
from motionile.modules.integrations.oauth_server import ClientCredentials

FORM_MEDIA_TYPE: Final = "application/x-www-form-urlencoded"
JSON_MEDIA_TYPE: Final = "application/json"
MAX_FORM_BYTES: Final = 16 * 1024
MAX_REGISTRATION_BYTES: Final = 16 * 1024
MAX_FORM_FIELDS: Final = 32
NO_STORE: Final = {"Cache-Control": "no-store", "Pragma": "no-cache"}
ASSERTION_FIELDS: Final = frozenset({"client_assertion", "client_assertion_type"})


def oauth_error_response(error: OAuthProtocolError) -> JSONResponse:
    body = OAuthErrorResponse(error=error.error, error_description=error.description)
    return JSONResponse(
        body.model_dump(exclude_none=True), status_code=error.status, headers={**NO_STORE, **error.headers}
    )


class OAuthProtocolRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def protocol_errors(request: Request) -> Response:
            try:
                return await handler(request)
            except OAuthProtocolError as error:
                return oauth_error_response(error)

        return protocol_errors


def media_type(request: Request) -> str:
    return request.headers.get("content-type", "").split(";", 1)[0].strip().lower()


async def bounded_body(request: Request, limit: int, error: str) -> bytes:
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        raise OAuthProtocolError(error, "the request body is too large")
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > limit:
            raise OAuthProtocolError(error, "the request body is too large")
    return bytes(body)


async def read_form(request: Request) -> dict[str, str]:
    if media_type(request) != FORM_MEDIA_TYPE:
        raise OAuthProtocolError("invalid_request", "send the request as application/x-www-form-urlencoded")
    body = await bounded_body(request, MAX_FORM_BYTES, "invalid_request")
    try:
        pairs = parse_qsl(body.decode("utf-8"), keep_blank_values=True, max_num_fields=MAX_FORM_FIELDS)
    except (UnicodeDecodeError, ValueError):
        raise OAuthProtocolError("invalid_request", "the form body is malformed") from None
    form: dict[str, str] = {}
    for name, value in pairs:
        if name in form:
            raise OAuthProtocolError("invalid_request", f"{name} must not be repeated")
        form[name] = value
    return form


async def read_json(request: Request) -> object:
    if media_type(request) != JSON_MEDIA_TYPE:
        raise OAuthProtocolError("invalid_client_metadata", "send the registration as application/json")
    body = await bounded_body(request, MAX_REGISTRATION_BYTES, "invalid_client_metadata")
    try:
        return orjson.loads(body)
    except orjson.JSONDecodeError:
        raise OAuthProtocolError("invalid_client_metadata", "the registration body is not JSON") from None


def basic_credentials(header: str) -> tuple[str, str]:
    scheme, _, encoded = header.partition(" ")
    if scheme.lower() != "basic" or not encoded:
        raise InvalidClientError("unsupported Authorization scheme")
    try:
        decoded = base64.b64decode(encoded.strip(), validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError):
        raise InvalidClientError("malformed Basic credentials") from None
    client_id, separator, secret = decoded.partition(":")
    if not separator:
        raise InvalidClientError("malformed Basic credentials")
    return unquote_plus(client_id), unquote_plus(secret)


def assertion_issuer(assertion: str) -> str | None:
    try:
        claims = jwt.decode(assertion, options={"verify_signature": False})
    except jwt.InvalidTokenError:
        return None
    issuer = claims.get("iss")
    return issuer if isinstance(issuer, str) else None


def assertion_credentials(form: dict[str, str]) -> ClientCredentials:
    if form.get("client_assertion_type") != JWT_BEARER_ASSERTION:
        raise OAuthProtocolError("invalid_request", "client_assertion_type must be the JWT bearer type")
    assertion = form.get("client_assertion", "")
    if not assertion or len(assertion) > MAX_ASSERTION_LENGTH:
        raise InvalidClientError("The client assertion is missing or too long.")
    client_id = form.get("client_id") or assertion_issuer(assertion)
    return ClientCredentials(client_id=client_id, client_secret=None, method="jwt", assertion=assertion)


def client_credentials(request: Request, form: dict[str, str]) -> ClientCredentials:
    header = request.headers.get("authorization")
    if ASSERTION_FIELDS & set(form):
        if header is not None or "client_secret" in form:
            raise OAuthProtocolError("invalid_request", "use only one client authentication method")
        return assertion_credentials(form)
    if header is not None:
        if "client_secret" in form:
            raise OAuthProtocolError("invalid_request", "use only one client authentication method")
        client_id, secret = basic_credentials(header)
        if "client_id" in form and form["client_id"] != client_id:
            raise OAuthProtocolError("invalid_request", "client_id does not match the Basic credentials")
        return ClientCredentials(client_id=client_id, client_secret=secret, method="basic")
    if "client_secret" in form:
        return ClientCredentials(client_id=form.get("client_id"), client_secret=form["client_secret"], method="post")
    return ClientCredentials(client_id=form.get("client_id"), client_secret=None, method="none")


def form_body_schema(required: list[str], properties: dict[str, str]) -> dict[str, Any]:
    return {
        "requestBody": {
            "required": True,
            "content": {
                FORM_MEDIA_TYPE: {
                    "schema": {
                        "type": "object",
                        "required": required,
                        "properties": {
                            name: {"type": "string", "description": description}
                            for name, description in properties.items()
                        },
                    }
                }
            },
        }
    }
