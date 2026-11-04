from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

from pydantic import SecretStr

from motionile.modules.publishing.domain import ConnectionKind, Platform
from motionile.modules.publishing.providers.base import (
    AccountContext,
    AccountDraft,
    AccountIdentity,
    AuthorizationRequest,
    CheckpointSink,
    ConnectRequest,
    ConnectResult,
    CredentialField,
    OAuthPublisherProvider,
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
from motionile.modules.publishing.providers.registry import ProviderRegistry

FAKE_TOKEN_LIFETIME = timedelta(hours=1)
FAKE_NOW = datetime(2026, 11, 2, 12, 0, tzinfo=UTC)
FAKE_AUTHORIZE_URL = "https://fake-platform.example/authorize"
FAKE_HOSTS = ("fake-platform.example",)
DENIED_CODE = "denied"
INVALID_KEY = "invalid"


@dataclass(slots=True)
class FakeScript:
    identities: list[AccountIdentity] = field(default_factory=list[AccountIdentity])
    failures: dict[Stage, deque[BaseException]] = field(default_factory=dict[Stage, deque[BaseException]])
    status: StatusResult = field(default_factory=lambda: StatusResult(PostState.NOT_FOUND))
    limits: ProviderLimits = field(default_factory=ProviderLimits)
    now: datetime = FAKE_NOW
    token_lifetime: timedelta = FAKE_TOKEN_LIFETIME
    selects_account: bool = False
    calls: list[Stage] = field(default_factory=list[Stage])
    revoked: list[str] = field(default_factory=list[str])
    requests: list[PublishRequest] = field(default_factory=list[PublishRequest])
    handles: list[UploadHandle] = field(default_factory=list[UploadHandle])
    queries: list[StatusQuery] = field(default_factory=list[StatusQuery])

    def fail_next(self, stage: Stage, error: BaseException) -> None:
        self.failures.setdefault(stage, deque()).append(error)

    def enter(self, stage: Stage) -> None:
        self.calls.append(stage)
        queued = self.failures.get(stage)
        if queued:
            raise queued.popleft()


def fake_descriptor(platform: Platform, *, selects_account: bool = False) -> ProviderDescriptor:
    is_oauth = platform.kind is ConnectionKind.OAUTH
    return ProviderDescriptor(
        platform=platform,
        kind=platform.kind,
        allowed_hosts=FAKE_HOSTS,
        uses_pkce=is_oauth,
        credential_fields=() if is_oauth else (CredentialField("api_key", "API key"),),
        selects_account=selects_account,
        revocable=True,
    )


class FakeProvider(OAuthPublisherProvider):
    def __init__(self, config: ProviderConfig, http: ProviderHttp, script: FakeScript) -> None:
        self.descriptor = fake_descriptor(config.platform, selects_account=script.selects_account)
        super().__init__(config, http)
        self.script = script

    def authorization_url(self, request: AuthorizationRequest) -> str:
        query = urlencode(
            {
                "state": request.state,
                "redirect_uri": request.redirect_uri,
                "scope": " ".join(request.scopes),
                "code_challenge": request.code_challenge or "",
            }
        )
        return f"{FAKE_AUTHORIZE_URL}?{query}"

    async def connect(self, request: ConnectRequest) -> ConnectResult:
        self.script.enter(Stage.CONNECT)
        secret = self.secret_of(request)
        tokens = TokenSet(
            access_token=SecretStr(f"fake-access-{secret}"),
            refresh_token=SecretStr(f"fake-refresh-{secret}"),
            expires_at=self.script.now + self.script.token_lifetime,
            scopes=request.scopes,
        )
        return ConnectResult(tuple(AccountDraft(identity, tokens) for identity in self.script.identities))

    def secret_of(self, request: ConnectRequest) -> str:
        if self.descriptor.kind is ConnectionKind.OAUTH:
            if request.code is None or request.code == DENIED_CODE:
                raise ProviderRejectedError("authorization_denied", "The platform did not grant access.")
            return request.code
        key = request.credentials.get("api_key")
        if key is None or key.get_secret_value() in {"", INVALID_KEY}:
            raise ProviderRejectedError("credentials_rejected", "The platform rejected the credentials.")
        return key.get_secret_value()

    async def refresh(self, context: AccountContext) -> TokenSet:
        self.script.enter(Stage.REFRESH)
        return TokenSet(
            access_token=SecretStr(f"fake-access-refreshed-{context.account_id}"),
            refresh_token=context.tokens.refresh_token,
            expires_at=self.script.now + self.script.token_lifetime,
            scopes=context.scopes,
        )

    async def validate(self, context: AccountContext) -> ValidationResult:
        self.script.enter(Stage.VALIDATE)
        identity = next(
            (item for item in self.script.identities if item.external_id == context.external_account_id),
            AccountIdentity(external_id=context.external_account_id),
        )
        return ValidationResult(identity=identity, scopes=context.scopes)

    async def limits(self, context: AccountContext) -> ProviderLimits:
        del context
        self.script.enter(Stage.LIMITS)
        return self.script.limits

    async def prepare(self, context: AccountContext, request: PublishRequest) -> UploadHandle:
        del context, request
        self.script.enter(Stage.PREPARE)
        return UploadHandle(state={"session": "fake-session"})

    async def upload(
        self, context: AccountContext, handle: UploadHandle, request: PublishRequest, sink: CheckpointSink
    ) -> UploadHandle:
        del context
        self.script.enter(Stage.UPLOAD)
        self.script.handles.append(handle)
        size = request.video.size_bytes if request.video is not None else 0
        finished = UploadHandle(state=handle.state, bytes_sent=size, completed=True)
        await sink.save(finished)
        return finished

    async def publish(self, context: AccountContext, handle: UploadHandle, request: PublishRequest) -> PublishResult:
        del handle
        self.script.requests.append(request)
        self.script.enter(Stage.PUBLISH)
        post_id = f"fake-{request.target_id}"
        return PublishResult(
            external_post_id=post_id, external_url=f"https://fake-platform.example/{context.account_id}/{post_id}"
        )

    async def fetch_status(self, context: AccountContext, query: StatusQuery) -> StatusResult:
        del context
        self.script.queries.append(query)
        self.script.enter(Stage.FETCH_STATUS)
        return self.script.status

    async def revoke(self, context: AccountContext) -> None:
        self.script.enter(Stage.REVOKE)
        self.script.revoked.append(context.external_account_id)


def register_fake_provider(registry: ProviderRegistry, platform: Platform, script: FakeScript) -> None:
    registry.replace(
        fake_descriptor(platform, selects_account=script.selects_account),
        lambda config, http: FakeProvider(config, http, script),
    )
