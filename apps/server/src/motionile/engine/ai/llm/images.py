import asyncio
import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Final, Protocol
from uuid import UUID

import structlog

from motionile.engine.ai.job_options import AspectName
from motionile.engine.ai.llm.config import RetryPolicy
from motionile.engine.ai.llm.litellm_client import Jitter, Sleep, secure_jitter
from motionile.engine.ai.llm.litellm_gateway import FailureKind
from motionile.engine.ai.llm.models import CallContext, LlmUsage, Span, Tracer
from motionile.engine.ai.llm.tracing import NoopTracer

logger = structlog.get_logger(__name__)

SAFETY_IDENTIFIER_PREFIX: Final = "motionile-user:"
SAFETY_IDENTIFIER_LENGTH: Final = 64
IMAGE_SPAN_PREFIX: Final = "image"
UNEXPECTED_ERROR: Final = "unexpected_error"
BLOCKED_SUFFIX: Final = ":blocked"


class ImageErrorCode(StrEnum):
    IMAGE_BLOCKED = "image_blocked"
    IMAGE_UNAVAILABLE = "image_unavailable"
    IMAGE_TIMEOUT = "image_timeout"
    IMAGE_OUTPUT_INVALID = "image_output_invalid"


class ImageGenerationError(Exception):
    code: ImageErrorCode = ImageErrorCode.IMAGE_UNAVAILABLE

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.code.value)


class ImageBlockedError(ImageGenerationError):
    code = ImageErrorCode.IMAGE_BLOCKED

    def __init__(self, stage: str | None = None) -> None:
        super().__init__()
        self.stage = stage


class ImageUnavailableError(ImageGenerationError):
    code = ImageErrorCode.IMAGE_UNAVAILABLE


class ImageTimeoutError(ImageGenerationError):
    code = ImageErrorCode.IMAGE_TIMEOUT


class ImageOutputInvalidError(ImageGenerationError):
    code = ImageErrorCode.IMAGE_OUTPUT_INVALID


class ImageProviderError(Exception):
    def __init__(self, kind: FailureKind, reason: str) -> None:
        super().__init__(reason)
        self.kind = kind
        self.reason = reason


@dataclass(frozen=True, slots=True)
class ImageRequest:
    prompt: str = field(repr=False)
    aspect: AspectName
    photographic: bool
    safety_identifier: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class RenderedImage:
    data: bytes = field(repr=False)
    input_tokens: int
    output_tokens: int
    cost_micros_usd: int | None
    embeds_content_credentials: bool


@dataclass(frozen=True, slots=True)
class ImageFacts:
    media_type: str
    width: int
    height: int


@dataclass(frozen=True, slots=True)
class GeneratedImage:
    data: bytes = field(repr=False)
    media_type: str
    width: int
    height: int
    provider: str
    model: str
    cost_micros_usd: int
    has_c2pa: bool
    attempts: int


class ImageBackend(Protocol):
    @property
    def provider(self) -> str: ...

    @property
    def model(self) -> str: ...

    async def render(self, request: ImageRequest, timeout_seconds: float) -> RenderedImage: ...


class ImageUsageLedger(Protocol):
    async def record(self, context: CallContext, usage: LlmUsage) -> None: ...


type ImageInspector = Callable[[bytes], ImageFacts]


@dataclass(frozen=True, slots=True)
class ImageClientConfig:
    retry: RetryPolicy = field(default_factory=lambda: RetryPolicy(attempts_per_model=2))
    timeout_seconds: float = 150.0
    timeout_grace_seconds: float = 5.0
    cost_fallback_micros_usd: int = 60_000


C2PA_MANIFEST_LABEL: Final = b"c2pa"


def contains_content_credentials(data: bytes) -> bool:
    return C2PA_MANIFEST_LABEL in data


def safety_identifier(user_id: UUID) -> str:
    digest = hashlib.sha256(f"{SAFETY_IDENTIFIER_PREFIX}{user_id}".encode()).hexdigest()
    return digest[:SAFETY_IDENTIFIER_LENGTH]


def attempt_context(context: CallContext, attempt: int) -> CallContext:
    return replace(context, call_key=f"{context.call_key}:image:{attempt}")


def blocked_context(context: CallContext, attempt: int) -> CallContext:
    return replace(context, call_key=f"{context.call_key}:image:{attempt}{BLOCKED_SUFFIX}")


def is_blocked_attempt(context: CallContext) -> bool:
    return context.call_key.endswith(BLOCKED_SUFFIX)


class TracedImageGenerator:
    def __init__(  # noqa: PLR0913
        self,
        backend: ImageBackend,
        *,
        ledger: ImageUsageLedger,
        inspect: ImageInspector,
        config: ImageClientConfig | None = None,
        tracer: Tracer | None = None,
        sleep: Sleep = asyncio.sleep,
        jitter: Jitter = secure_jitter,
    ) -> None:
        self._backend = backend
        self._ledger = ledger
        self._inspect = inspect
        self._config = config or ImageClientConfig()
        self._tracer: Tracer = tracer or NoopTracer()
        self._sleep = sleep
        self._jitter = jitter

    @property
    def name(self) -> str:
        return self._backend.provider

    @property
    def model(self) -> str:
        return self._backend.model

    async def generate(self, request: ImageRequest, context: CallContext) -> GeneratedImage:
        summary = f"{self.name}/{self.model} {request.aspect}"
        span = self._tracer.span(context, f"{IMAGE_SPAN_PREFIX}.{context.stage}", summary)
        try:
            return await self._generate(request, context, span)
        except ImageGenerationError as error:
            span.fail(error.code.value)
            raise
        except BaseException:
            span.fail(UNEXPECTED_ERROR)
            raise
        finally:
            span.end()

    async def _generate(self, request: ImageRequest, context: CallContext, span: Span) -> GeneratedImage:
        policy = self._config.retry
        failures: list[FailureKind] = []
        attempt = 0
        while True:
            attempt += 1
            try:
                rendered = await self._render(request)
            except ImageBlockedError:
                await self._record(blocked_context(context, attempt), self._usage(0, 0, 0))
                raise
            except ImageProviderError as failure:
                failures.append(failure.kind)
                logger.warning(
                    "image.request_failed",
                    provider=self.name,
                    model=self.model,
                    attempt=attempt,
                    kind=failure.kind.value,
                    reason=failure.reason,
                )
                if failure.kind is FailureKind.PERMANENT or attempt >= policy.attempts_per_model:
                    raise self._exhausted(failures) from None
                await self._sleep(policy.delay(attempt, self._jitter()))
                continue
            return await self._accept(rendered, context, attempt, span)

    async def _render(self, request: ImageRequest) -> RenderedImage:
        timeout = self._config.timeout_seconds
        try:
            async with asyncio.timeout(timeout + self._config.timeout_grace_seconds):
                return await self._backend.render(request, timeout)
        except TimeoutError:
            raise ImageProviderError(FailureKind.TIMEOUT, "deadline_exceeded") from None

    async def _accept(self, rendered: RenderedImage, context: CallContext, attempt: int, span: Span) -> GeneratedImage:
        cost = rendered.cost_micros_usd
        if cost is None:
            cost = self._config.cost_fallback_micros_usd
        usage = self._usage(rendered.input_tokens, rendered.output_tokens, cost)
        await self._record(attempt_context(context, attempt), usage)
        span.set_usage(usage)
        try:
            facts = self._inspect(rendered.data)
        except ValueError:
            raise ImageOutputInvalidError from None
        span.set_output(f"{facts.width}x{facts.height} {facts.media_type}")
        return GeneratedImage(
            data=rendered.data,
            media_type=facts.media_type,
            width=facts.width,
            height=facts.height,
            provider=self.name,
            model=self.model,
            cost_micros_usd=cost,
            has_c2pa=rendered.embeds_content_credentials and contains_content_credentials(rendered.data),
            attempts=attempt,
        )

    def _usage(self, input_tokens: int, output_tokens: int, cost_micros_usd: int) -> LlmUsage:
        return LlmUsage(
            provider=self.name,
            model=self.model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cached_input_tokens=0,
            cost_micros_usd=cost_micros_usd,
        )

    async def _record(self, context: CallContext, usage: LlmUsage) -> None:
        await self._ledger.record(context, usage)

    @staticmethod
    def _exhausted(failures: list[FailureKind]) -> ImageGenerationError:
        if failures and all(kind is FailureKind.TIMEOUT for kind in failures):
            return ImageTimeoutError()
        return ImageUnavailableError()
