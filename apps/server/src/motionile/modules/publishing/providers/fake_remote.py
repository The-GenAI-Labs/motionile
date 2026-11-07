import hashlib
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import replace
from datetime import timedelta
from functools import partial
from typing import Final
from urllib.parse import urlsplit
from uuid import UUID

from motionile.core.clock import Clock
from motionile.core.http.safe_client import OutboundRequestBlockedError, SafeHttpClient, is_forbidden_address
from motionile.modules.publishing.domain import ConnectionKind, Platform
from motionile.modules.publishing.providers.article_content import (
    disclosure_line_of,
    with_html_line,
    with_markdown_line,
)
from motionile.modules.publishing.providers.base import (
    AccountContext,
    AccountIdentity,
    CheckpointSink,
    ConnectRequest,
    ConnectResult,
    JsonValue,
    PostState,
    ProviderConfig,
    ProviderDescriptor,
    ProviderHttp,
    ProviderLimits,
    PublishRequest,
    PublishResult,
    StatusQuery,
    StatusResult,
    TokenSet,
    UploadHandle,
    ValidationResult,
)
from motionile.modules.publishing.providers.errors import ProviderRejectedError, Stage
from motionile.modules.publishing.providers.fake import (
    FAKE_HOSTS,
    INVALID_KEY,
    FakeProvider,
    FakeScript,
    fake_descriptor,
)
from motionile.modules.publishing.providers.fake_world import CallRecord, FakeWorld
from motionile.modules.publishing.providers.registry import ProviderRegistry
from motionile.modules.publishing.providers.site_guard import checked_site_url

SITE_FIELD: Final = "site_url"
HTTPS_PORT: Final = 443
IDENTITY_DIGEST_CHARS: Final = 10
REMOTE_TOKEN_LIFETIME: Final = timedelta(days=30)


def default_identity(platform: Platform, seed: str) -> AccountIdentity:
    digest = hashlib.sha256(seed.encode()).hexdigest()[:IDENTITY_DIGEST_CHARS]
    return AccountIdentity(
        external_id=f"fake-{platform.value}-{digest}",
        handle=f"@fake_{digest}",
        display_name=f"{platform.value.title()} {digest}",
    )


class RemoteFakeProvider(FakeProvider):
    def __init__(
        self,
        config: ProviderConfig,
        http: ProviderHttp,
        world: FakeWorld,
        descriptor: ProviderDescriptor,
        clock: Clock,
    ) -> None:
        super().__init__(config, http, FakeScript(now=clock.now(), token_lifetime=REMOTE_TOKEN_LIFETIME))
        self.descriptor = descriptor
        self.world = world

    def secret_of(self, request: ConnectRequest) -> str:
        if self.descriptor.kind is ConnectionKind.OAUTH:
            return super().secret_of(request)
        for item in self.descriptor.credential_fields:
            if not item.secret:
                continue
            value = request.credentials.get(item.name)
            if value is not None and value.get_secret_value() not in {"", INVALID_KEY}:
                return value.get_secret_value()
        raise ProviderRejectedError("credentials_rejected", "The platform rejected the credentials.")

    def identity_seed(self, request: ConnectRequest) -> str:
        if self.descriptor.kind is ConnectionKind.OAUTH:
            return self.secret_of(request)
        return "|".join(value.get_secret_value() for _, value in sorted(request.credentials.items()))

    async def connect(self, request: ConnectRequest) -> ConnectResult:
        await self._require_public_site(request)
        seed = self.identity_seed(request)
        scripted = await self.world.identities_for(self.config.platform)
        self.script.identities = (
            [item.identity() for item in scripted] if scripted else [default_identity(self.config.platform, seed)]
        )
        return await self._around(Stage.CONNECT, None, partial(FakeProvider.connect, self, request))

    async def refresh(self, context: AccountContext) -> TokenSet:
        return await self._around(Stage.REFRESH, context.account_id, partial(FakeProvider.refresh, self, context))

    async def validate(self, context: AccountContext) -> ValidationResult:
        return await self._around(Stage.VALIDATE, context.account_id, partial(FakeProvider.validate, self, context))

    async def limits(self, context: AccountContext) -> ProviderLimits:
        scripted = await self.world.limits_for(self.config.platform, context.account_id)
        self.script.limits = scripted.limits() if scripted is not None else ProviderLimits()
        return await self._around(Stage.LIMITS, context.account_id, partial(FakeProvider.limits, self, context))

    async def prepare(self, context: AccountContext, request: PublishRequest) -> UploadHandle:
        return await self._around(
            Stage.PREPARE,
            context.account_id,
            partial(FakeProvider.prepare, self, context, request),
            request,
        )

    async def upload(
        self, context: AccountContext, handle: UploadHandle, request: PublishRequest, sink: CheckpointSink
    ) -> UploadHandle:
        return await self._around(
            Stage.UPLOAD,
            context.account_id,
            partial(FakeProvider.upload, self, context, handle, request, sink),
            request,
        )

    async def publish(self, context: AccountContext, handle: UploadHandle, request: PublishRequest) -> PublishResult:
        return await self._around(
            Stage.PUBLISH,
            context.account_id,
            partial(FakeProvider.publish, self, context, handle, request),
            request,
        )

    async def fetch_status(self, context: AccountContext, query: StatusQuery) -> StatusResult:
        scripted = await self.world.status_for(self.config.platform, context.account_id)
        self.script.status = scripted.result() if scripted is not None else StatusResult(PostState.NOT_FOUND)
        return await self._around(
            Stage.FETCH_STATUS, context.account_id, partial(FakeProvider.fetch_status, self, context, query)
        )

    async def revoke(self, context: AccountContext) -> None:
        await self._around(Stage.REVOKE, context.account_id, partial(FakeProvider.revoke, self, context))

    async def _require_public_site(self, request: ConnectRequest) -> None:
        site = request.credentials.get(SITE_FIELD)
        if site is None:
            return
        host = urlsplit(checked_site_url(site.get_secret_value())).hostname
        if host is None or not isinstance(self.http, SafeHttpClient):
            return
        try:
            addresses = await self.http.resolver(host, HTTPS_PORT)
        except OutboundRequestBlockedError:
            return
        if any(is_forbidden_address(address) for address in addresses):
            raise OutboundRequestBlockedError(f"{host} resolves to a forbidden address")

    async def _around[ResultT](
        self,
        stage: Stage,
        account_id: UUID | None,
        call: Callable[[], Awaitable[ResultT]],
        request: PublishRequest | None = None,
    ) -> ResultT:
        scripted = await self.world.take_failure(self.config.platform, account_id, stage)
        if scripted is not None:
            self.script.fail_next(stage, scripted.error())
        failed = True
        try:
            result = await call()
            failed = False
            return result
        finally:
            await self.world.record(self._record(stage, account_id, request, failed=failed))

    def _record(
        self, stage: Stage, account_id: UUID | None, request: PublishRequest | None, *, failed: bool
    ) -> CallRecord:
        at = self.script.now
        if request is None:
            return CallRecord(stage=stage, platform=self.config.platform, account_id=account_id, at=at, failed=failed)
        video = request.video
        return CallRecord(
            stage=stage,
            platform=self.config.platform,
            account_id=account_id,
            at=at,
            failed=failed,
            target_id=request.target_id,
            title=request.title,
            caption=request.caption,
            hashtags=list(request.hashtags),
            settings=dict(request.settings),
            embed_url=request.embed_url,
            canonical_url=request.canonical_url,
            has_article=request.article is not None,
            article_text=article_text(request.article, disclosure_line_of(request.settings)),
            has_thumbnail=request.thumbnail is not None,
            has_subtitles=request.subtitles is not None,
            video_width=video.width if video is not None else None,
            video_height=video.height if video is not None else None,
            video_pulled_by_url=video is not None and video.signed_url is not None,
        )


def article_text(article: Mapping[str, JsonValue] | None, disclosure_line: str | None) -> str | None:
    if article is None:
        return None
    markdown, markup = (value if isinstance(value := article.get(key), str) else None for key in ("markdown", "html"))
    delivered = (with_markdown_line(markdown, disclosure_line), with_html_line(markup, disclosure_line))
    return " ".join(part for part in delivered if part is not None)


def fake_registry(real: ProviderRegistry, world: FakeWorld, clock: Clock) -> ProviderRegistry:
    registry = ProviderRegistry()
    for platform in Platform:
        descriptor = faked_descriptor(real, platform)

        def build(
            config: ProviderConfig, http: ProviderHttp, descriptor: ProviderDescriptor = descriptor
        ) -> RemoteFakeProvider:
            return RemoteFakeProvider(config, http, world, descriptor, clock)

        registry.add(descriptor, build)
    return registry


def faked_descriptor(real: ProviderRegistry, platform: Platform) -> ProviderDescriptor:
    if not real.has(platform):
        return fake_descriptor(platform)
    descriptor = real.descriptor(platform)
    if descriptor.allowed_hosts is None:
        return descriptor
    return replace(descriptor, allowed_hosts=FAKE_HOSTS)
