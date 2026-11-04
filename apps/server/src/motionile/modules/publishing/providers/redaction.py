import base64
import binascii
from collections.abc import Iterable, Mapping
from dataclasses import replace

from motionile.core.http.safe_client import SafeResponse
from motionile.modules.publishing.providers.base import ProviderConfig, ProviderHttp

REDACTED = b"[redacted]"
AUTHORIZATION_HEADERS = frozenset({"authorization", "proxy-authorization"})
KEY_HEADERS = frozenset({"api-key", "x-api-key"})
MIN_SECRET_CHARS = 8
SENSITIVE_FORM_KEYS = frozenset(
    {"client_secret", "refresh_token", "access_token", "fb_exchange_token", "code", "code_verifier", "token"}
)


class RedactingHttp:
    def __init__(self, inner: ProviderHttp, secrets: Iterable[str] = ()) -> None:
        self._inner = inner
        self._secrets: set[str] = set()
        self.learn(*secrets)

    def learn(self, *values: str) -> None:
        self._secrets.update(value for value in values if len(value) >= MIN_SECRET_CHARS)

    async def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        content: bytes | None = None,
        max_bytes: int | None = None,
    ) -> SafeResponse:
        self._learn_headers(headers)
        response = await self._inner.request(method, url, headers=headers, content=content, max_bytes=max_bytes)
        return self._clean(response)

    async def post_form(
        self, url: str, data: Mapping[str, str], *, headers: Mapping[str, str] | None = None
    ) -> SafeResponse:
        self._learn_headers(headers)
        self.learn(*(value for key, value in data.items() if key in SENSITIVE_FORM_KEYS))
        return self._clean(await self._inner.post_form(url, data, headers=headers))

    def pinned(self, host: str) -> "RedactingHttp":
        return RedactingHttp(self._inner.pinned(host), self._secrets)

    def _learn_headers(self, headers: Mapping[str, str] | None) -> None:
        for name, value in (headers or {}).items():
            lowered = name.lower()
            if lowered in KEY_HEADERS:
                self.learn(value)
            elif lowered in AUTHORIZATION_HEADERS:
                self._learn_authorization(value)

    def _learn_authorization(self, value: str) -> None:
        scheme, separator, credential = value.partition(" ")
        if not separator:
            self.learn(value)
            return
        self.learn(credential)
        if scheme.lower() == "basic":
            self.learn(_basic_secret(credential))

    def _clean(self, response: SafeResponse) -> SafeResponse:
        content = response.content
        for secret in self._secrets:
            content = content.replace(secret.encode(), REDACTED)
        return response if content == response.content else replace(response, content=content)


def _basic_secret(credential: str) -> str:
    try:
        decoded = base64.b64decode(credential, validate=True).decode()
    except (binascii.Error, UnicodeDecodeError):
        return ""
    return decoded.partition(":")[2]


def client_secrets(config: ProviderConfig) -> list[str]:
    return [config.client.client_secret.get_secret_value()] if config.client is not None else []
