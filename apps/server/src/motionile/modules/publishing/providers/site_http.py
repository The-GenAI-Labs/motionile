from collections.abc import Mapping

from motionile.core.http.safe_client import HostPinViolationError, SafeResponse
from motionile.modules.publishing.providers.base import ProviderHttp
from motionile.modules.publishing.providers.site_guard import host_of, redirected_elsewhere


class SiteHttp:
    def __init__(self, inner: ProviderHttp) -> None:
        self._inner = inner

    async def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        content: bytes | None = None,
        max_bytes: int | None = None,
    ) -> SafeResponse:
        try:
            return await self._inner.request(method, url, headers=headers, content=content, max_bytes=max_bytes)
        except HostPinViolationError as error:
            raise redirected_elsewhere(error.url) from None

    async def post_form(
        self, url: str, data: Mapping[str, str], *, headers: Mapping[str, str] | None = None
    ) -> SafeResponse:
        try:
            return await self._inner.post_form(url, data, headers=headers)
        except HostPinViolationError as error:
            raise redirected_elsewhere(error.url) from None

    def pinned(self, host: str) -> "SiteHttp":
        return SiteHttp(self._inner.pinned(host))


def pinned_to_site(http: ProviderHttp, site: str) -> SiteHttp:
    return SiteHttp(http.pinned(host_of(site)))
