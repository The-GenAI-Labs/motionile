import base64
from dataclasses import dataclass, field
from uuid import uuid4

import pytest
from pydantic import SecretStr
from tests.unit.engine.ai.llm.support import RecordingTracer, Sleeps, half_jitter
from tests.unit.engine.media.support import RecordingLedger, call_context, webp_frame

from motionile.engine.ai.llm import litellm_gateway as gateway
from motionile.engine.ai.llm.config import RetryPolicy
from motionile.engine.ai.llm.images import (
    ImageBlockedError,
    ImageClientConfig,
    ImageOutputInvalidError,
    ImageProviderError,
    ImageRequest,
    ImageTimeoutError,
    ImageUnavailableError,
    RenderedImage,
    TracedImageGenerator,
    is_blocked_attempt,
    safety_identifier,
)
from motionile.engine.ai.llm.litellm_gateway import FailureKind, litellm
from motionile.engine.media.images.openai_gpt_image import OpenAiGptImageBackend, OpenAiImageConfig
from motionile.engine.media.variants import inspect_image

REQUEST = ImageRequest(prompt="a calm lake", aspect="16:9", photographic=False, safety_identifier="hashed-user")
CONFIG = ImageClientConfig(retry=RetryPolicy(attempts_per_model=3, base_delay_seconds=1.0, max_delay_seconds=4.0))


@dataclass
class ScriptedBackend:
    steps: list[RenderedImage | Exception]
    provider: str = "openai"
    model: str = "gpt-image-test"
    timeouts: list[float] = field(default_factory=list[float])

    async def render(self, request: ImageRequest, timeout_seconds: float) -> RenderedImage:
        del request
        self.timeouts.append(timeout_seconds)
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


def rendered(cost: int | None = 41_000, data: bytes | None = None, *, credentials: bool = True) -> RenderedImage:
    return RenderedImage(
        data=data if data is not None else webp_frame("image"),
        input_tokens=40,
        output_tokens=1_000,
        cost_micros_usd=cost,
        embeds_content_credentials=credentials,
    )


def build(backend: ScriptedBackend) -> tuple[TracedImageGenerator, RecordingLedger, RecordingTracer, Sleeps]:
    ledger, tracer, sleeps = RecordingLedger(), RecordingTracer(), Sleeps()
    generator = TracedImageGenerator(
        backend, ledger=ledger, inspect=inspect_image, config=CONFIG, tracer=tracer, sleep=sleeps, jitter=half_jitter
    )
    return generator, ledger, tracer, sleeps


async def test_a_generated_image_is_inspected_recorded_and_traced() -> None:
    generator, ledger, tracer, _ = build(ScriptedBackend([rendered()]))

    image = await generator.generate(REQUEST, call_context("job:scene"))

    assert (image.media_type, image.width, image.height) == ("image/webp", 640, 360)
    assert (image.provider, image.model, image.cost_micros_usd, image.attempts) == (
        "openai",
        "gpt-image-test",
        41_000,
        1,
    )
    assert image.has_c2pa is False
    context, usage = ledger.records[0]
    assert context.call_key == "job:scene:image:1"
    assert (usage.provider, usage.input_tokens, usage.output_tokens, usage.cost_micros_usd) == (
        "openai",
        40,
        1_000,
        41_000,
    )
    name, summary, span = tracer.spans[0]
    assert name == "image.media"
    assert "a calm lake" not in summary
    assert span.ended == 1
    assert span.failures == []


async def test_a_missing_provider_cost_uses_the_configured_fallback() -> None:
    generator, ledger, _, _ = build(ScriptedBackend([rendered(cost=None)]))

    image = await generator.generate(REQUEST, call_context())

    assert image.cost_micros_usd == CONFIG.cost_fallback_micros_usd
    assert ledger.records[0][1].cost_micros_usd == CONFIG.cost_fallback_micros_usd


async def test_content_credentials_need_both_the_provider_claim_and_the_manifest() -> None:
    generator, _, _, _ = build(ScriptedBackend([rendered(data=webp_frame("a") + b"c2pa")]))

    assert (await generator.generate(REQUEST, call_context())).has_c2pa


async def test_transient_failures_are_retried_with_backoff() -> None:
    backend = ScriptedBackend([ImageProviderError(FailureKind.TRANSIENT, "busy"), rendered()])
    generator, ledger, _, sleeps = build(backend)

    image = await generator.generate(REQUEST, call_context("k"))

    assert image.attempts == 2
    assert sleeps.delays == [0.75]
    assert [context.call_key for context, _ in ledger.records] == ["k:image:2"]


async def test_a_moderation_block_is_final_recorded_and_never_retried() -> None:
    generator, ledger, tracer, sleeps = build(ScriptedBackend([ImageBlockedError("input"), rendered()]))

    with pytest.raises(ImageBlockedError):
        await generator.generate(REQUEST, call_context())

    assert sleeps.delays == []
    assert ledger.records[0][1].cost_micros_usd == 0
    assert ledger.records[0][0].call_key.endswith(":image:1:blocked")
    assert is_blocked_attempt(ledger.records[0][0])
    assert tracer.spans[0][2].failures == ["image_blocked"]


async def test_permanent_failures_stop_at_once() -> None:
    generator, ledger, _, _ = build(ScriptedBackend([ImageProviderError(FailureKind.PERMANENT, "denied")]))

    with pytest.raises(ImageUnavailableError):
        await generator.generate(REQUEST, call_context())

    assert ledger.records == []


async def test_repeated_timeouts_surface_as_a_timeout() -> None:
    steps: list[RenderedImage | Exception] = [ImageProviderError(FailureKind.TIMEOUT, "slow") for _ in range(3)]
    generator, _, _, _ = build(ScriptedBackend(steps))

    with pytest.raises(ImageTimeoutError):
        await generator.generate(REQUEST, call_context())


async def test_unreadable_provider_bytes_are_charged_and_refused() -> None:
    generator, ledger, _, _ = build(ScriptedBackend([rendered(data=b"not an image")]))

    with pytest.raises(ImageOutputInvalidError):
        await generator.generate(REQUEST, call_context())

    assert len(ledger.records) == 1


def test_safety_identifiers_are_stable_hashes_of_the_user() -> None:
    user_id = uuid4()

    assert safety_identifier(user_id) == safety_identifier(user_id)
    assert str(user_id) not in safety_identifier(user_id)
    assert len(safety_identifier(user_id)) == 64


def image_response(data: bytes, output_tokens: int = 1_000) -> object:
    usage = litellm.types.utils.ImageUsage(
        input_tokens=50,
        output_tokens=output_tokens,
        total_tokens=50 + output_tokens,
        input_tokens_details={"image_tokens": 0, "text_tokens": 50},
    )
    return litellm.types.utils.ImageResponse(
        data=[litellm.types.utils.ImageObject(b64_json=base64.b64encode(data).decode("ascii"))], usage=usage
    )


@dataclass
class ScriptedImages:
    steps: list[object]
    requests: list[dict[str, object]] = field(default_factory=list[dict[str, object]])

    async def __call__(self, **kwargs: object) -> object:
        self.requests.append(kwargs)
        step = self.steps.pop(0)
        if isinstance(step, BaseException):
            raise step
        return step


OPENAI = OpenAiImageConfig(api_key=SecretStr("sk-image-test-key"), model="gpt-image-2.5-flare-2026-09-08")


async def test_the_openai_backend_sends_the_pinned_settings_and_the_explicit_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    script = ScriptedImages([image_response(b"\x89PNG-bytes")])
    monkeypatch.setattr(litellm, "aimage_generation", script)

    result = await OpenAiGptImageBackend(OPENAI).render(
        ImageRequest(prompt="p", aspect="9:16", photographic=False, safety_identifier="hashed"), 90.0
    )

    request = script.requests[0]
    assert request["api_key"] == "sk-image-test-key"
    assert (request["size"], request["quality"], request["output_format"]) == ("864x1536", "medium", "webp")
    assert (request["moderation"], request["background"], request["n"]) == ("auto", "opaque", 1)
    assert (request["output_compression"], request["timeout"], request["max_retries"]) == (85, 90.0, 0)
    assert "user" not in request
    assert result.data == b"\x89PNG-bytes"
    assert result.cost_micros_usd is not None
    assert result.cost_micros_usd > 0
    assert result.embeds_content_credentials


async def test_missing_usage_leaves_the_cost_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(litellm, "aimage_generation", ScriptedImages([image_response(b"x", output_tokens=0)]))

    result = await OpenAiGptImageBackend(OPENAI).render(REQUEST, 30.0)

    assert result.cost_micros_usd is None


async def test_the_safety_identifier_is_sent_only_when_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    script = ScriptedImages([image_response(b"x")])
    monkeypatch.setattr(litellm, "aimage_generation", script)
    config = OpenAiImageConfig(api_key=SecretStr("k"), model="gpt-image-test", send_safety_identifier=True)

    await OpenAiGptImageBackend(config).render(REQUEST, 30.0)

    assert script.requests[0]["user"] == "hashed-user"


def moderation_blocked() -> BaseException:
    error = litellm.exceptions.BadRequestError(
        "Your request was rejected", llm_provider="openai", model="gpt-image-test"
    )
    error.body = {"error": {"code": "moderation_blocked", "moderation_details": {"moderation_stage": "output"}}}
    return error


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (litellm.exceptions.RateLimitError("slow", llm_provider="openai", model="m"), FailureKind.TRANSIENT),
        (litellm.exceptions.AuthenticationError("no", llm_provider="openai", model="m"), FailureKind.PERMANENT),
        (litellm.exceptions.Timeout("slow", model="m", llm_provider="openai"), FailureKind.TIMEOUT),
    ],
)
async def test_provider_errors_are_classified(
    monkeypatch: pytest.MonkeyPatch, error: BaseException, expected: FailureKind
) -> None:
    monkeypatch.setattr(litellm, "aimage_generation", ScriptedImages([error]))

    with pytest.raises(ImageProviderError) as raised:
        await OpenAiGptImageBackend(OPENAI).render(REQUEST, 30.0)

    assert raised.value.kind is expected


async def test_a_moderation_block_names_its_stage(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(litellm, "aimage_generation", ScriptedImages([moderation_blocked()]))

    with pytest.raises(ImageBlockedError) as raised:
        await OpenAiGptImageBackend(OPENAI).render(REQUEST, 30.0)

    assert raised.value.stage == "output"


def test_content_policy_errors_are_moderation_blocks() -> None:
    error = litellm.exceptions.ContentPolicyViolationError("no", model="m", llm_provider="openai")

    assert gateway.is_moderation_block(error)
    assert not gateway.is_moderation_block(ValueError("moderation_blocked"))


@pytest.mark.parametrize("item", [{"b64_json": ""}, {"b64_json": "@@@"}, {"url": "https://example.com/x.png"}])
def test_unusable_image_payloads_are_refused(item: dict[str, str]) -> None:
    with pytest.raises(gateway.UnusableResponseError):
        gateway.decoded_image(item)
