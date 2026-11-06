import base64
from dataclasses import dataclass, field

import httpx
import orjson
import pytest
from pydantic import SecretStr
from tests.unit.engine.media.support import Script, Sleeps, call_context, json_response, safe_client, webp_frame

from motionile.engine.ai.llm.images import (
    GeneratedImage,
    ImageBlockedError,
    ImageGenerationError,
    ImageProviderError,
    ImageRequest,
    ImageUnavailableError,
)
from motionile.engine.ai.llm.litellm_gateway import FailureKind
from motionile.engine.ai.llm.models import CallContext
from motionile.engine.media.images.base import ImageRouter
from motionile.engine.media.images.bfl_flux3 import BflConfig, BflFlux3Backend
from motionile.engine.media.images.fake import BLOCKED_MARKER, UNAVAILABLE_MARKER, FakeImageBackend
from motionile.engine.media.images.gemini_image import GeminiImageBackend, GeminiImageConfig
from motionile.engine.media.variants import inspect_image

REQUEST = ImageRequest(prompt="a calm lake", aspect="16:9", photographic=True, safety_identifier="hashed-user")
BFL = BflConfig(api_key=SecretStr("bfl-secret-key"), poll_interval_seconds=1.5, max_wait_seconds=6.0)
POLLING_URL = "https://gateway.bfl.ai/v1/get_result?id=abc"
SAMPLE_URL = "https://delivery.eu.bfl.ai/results/abc/sample.jpeg?sig=1"


def bfl(*responses: httpx.Response | Exception) -> tuple[BflFlux3Backend, Script, Sleeps]:
    script, sleeps = Script(list(responses)), Sleeps()
    return BflFlux3Backend(safe_client(script), BFL, sleep=sleeps), script, sleeps


def submitted(polling_url: str = POLLING_URL) -> httpx.Response:
    return json_response({"id": "abc", "polling_url": polling_url, "cost": 4.8})


def status(value: str, **extra: object) -> httpx.Response:
    return json_response({"status": value, **extra})


async def test_bfl_submits_polls_and_downloads_without_the_key() -> None:
    image = webp_frame("bfl")
    backend, script, sleeps = bfl(
        submitted(),
        status("Pending"),
        json_response({"status": "Generating"}, status=503),
        status("Ready", result={"sample": SAMPLE_URL}),
        httpx.Response(200, content=image),
    )

    result = await backend.render(REQUEST, 120.0)

    assert result.data == image
    assert result.cost_micros_usd == 48_000
    submit, *_, download = script.requests
    assert (submit.headers["host"], submit.url.path) == ("api.bfl.ai", "/v1/flux-3-image")
    assert submit.headers["x-key"] == "bfl-secret-key"
    assert orjson.loads(submit.content) == {
        "prompt": "a calm lake",
        "aspect_ratio": "16:9",
        "resolution": "1k",
        "safety_tolerance": 0,
        "grounding": False,
        "user": "hashed-user",
    }
    assert all(request.headers["x-key"] == "bfl-secret-key" for request in script.requests[1:4])
    assert "x-key" not in download.headers
    assert sleeps.delays == [1.5, 1.5, 1.5]


@pytest.mark.parametrize(("moderated", "stage"), [("Request Moderated", "input"), ("Content Moderated", "output")])
async def test_bfl_moderation_is_a_block(moderated: str, stage: str) -> None:
    backend, _, _ = bfl(submitted(), status(moderated))

    with pytest.raises(ImageBlockedError) as raised:
        await backend.render(REQUEST, 120.0)

    assert raised.value.stage == stage


@pytest.mark.parametrize(
    "polling_url",
    ["https://evil.example.com/poll", "http://gateway.bfl.ai/poll", "https://delivery.bfl.ai/poll"],
)
async def test_bfl_refuses_polling_urls_off_its_hosts(polling_url: str) -> None:
    backend, script, _ = bfl(submitted(polling_url))

    with pytest.raises(ImageProviderError):
        await backend.render(REQUEST, 120.0)

    assert len(script.requests) == 1


async def test_bfl_refuses_a_sample_off_its_hosts() -> None:
    backend, script, _ = bfl(submitted(), status("Ready", result={"sample": "https://cdn.example.com/x.jpg"}))

    with pytest.raises(ImageProviderError) as raised:
        await backend.render(REQUEST, 120.0)

    assert raised.value.kind is FailureKind.PERMANENT
    assert len(script.requests) == 2


async def test_bfl_gives_up_after_the_polling_deadline_without_resubmitting() -> None:
    backend, _, sleeps = bfl(submitted(), *(status("Pending") for _ in range(4)))

    with pytest.raises(ImageProviderError) as raised:
        await backend.render(REQUEST, 120.0)

    assert raised.value.kind is FailureKind.PERMANENT
    assert raised.value.reason == "bfl_poll_deadline"
    assert len(sleeps.delays) == 4


@pytest.mark.parametrize(("code", "kind"), [(429, FailureKind.TRANSIENT), (402, FailureKind.PERMANENT)])
async def test_bfl_submission_errors_are_classified(code: int, kind: FailureKind) -> None:
    backend, _, _ = bfl(json_response({"detail": "x"}, status=code))

    with pytest.raises(ImageProviderError) as raised:
        await backend.render(REQUEST, 120.0)

    assert raised.value.kind is kind


async def test_bfl_task_errors_are_permanent() -> None:
    backend, _, _ = bfl(submitted(), status("Error"))

    with pytest.raises(ImageProviderError) as raised:
        await backend.render(REQUEST, 120.0)

    assert raised.value.kind is FailureKind.PERMANENT


def interaction(*steps: object) -> httpx.Response:
    return json_response({"id": "i1", "steps": list(steps)})


async def test_gemini_reads_the_last_image_block() -> None:
    image = webp_frame("gemini")
    encoded = base64.b64encode(image).decode("ascii")
    script = Script(
        [
            interaction(
                {"type": "thought", "content": []},
                {
                    "type": "model_output",
                    "content": [{"type": "text", "text": "here"}, {"type": "image", "data": encoded}],
                },
            )
        ]
    )
    backend = GeminiImageBackend(safe_client(script), GeminiImageConfig(api_key=SecretStr("gemini-key")))

    result = await backend.render(REQUEST, 60.0)

    assert result.data == image
    assert result.cost_micros_usd == 33_600
    assert not result.embeds_content_credentials
    request = script.requests[0]
    assert (request.headers["host"], request.url.path) == ("generativelanguage.googleapis.com", "/v1beta/interactions")
    assert request.headers["x-goog-api-key"] == "gemini-key"
    assert request.headers["Api-Revision"] == "2026-05-20"
    body = orjson.loads(request.content)
    assert body["response_format"] == {
        "type": "image",
        "mime_type": "image/jpeg",
        "aspect_ratio": "16:9",
        "image_size": "1K",
    }


async def test_gemini_without_an_image_is_treated_as_a_block() -> None:
    script = Script([interaction({"type": "model_output", "content": [{"type": "text", "text": "I cannot"}]})])
    backend = GeminiImageBackend(safe_client(script), GeminiImageConfig(api_key=SecretStr("gemini-key")))

    with pytest.raises(ImageBlockedError):
        await backend.render(REQUEST, 60.0)


async def test_the_fake_backend_is_deterministic_and_scriptable() -> None:
    backend = FakeImageBackend()

    first = await backend.render(REQUEST, 1.0)
    inspect_image(first.data)
    with pytest.raises(ImageBlockedError):
        await backend.render(ImageRequest(f"x {BLOCKED_MARKER}", "1:1", False, "u"), 1.0)
    with pytest.raises(ImageProviderError):
        await backend.render(ImageRequest(f"x {UNAVAILABLE_MARKER}", "1:1", False, "u"), 1.0)
    assert FakeImageBackend().prompts == []
    assert (await FakeImageBackend().render(REQUEST, 1.0)).data == first.data


@dataclass
class StubGenerator:
    name: str
    outcome: GeneratedImage | ImageGenerationError
    calls: list[str] = field(default_factory=list[str])
    model: str = "stub"

    async def generate(self, request: ImageRequest, context: CallContext) -> GeneratedImage:
        del context
        self.calls.append(request.prompt)
        if isinstance(self.outcome, ImageGenerationError):
            raise self.outcome
        return self.outcome


def generated(provider: str) -> GeneratedImage:
    return GeneratedImage(
        data=b"x",
        media_type="image/webp",
        width=1,
        height=1,
        provider=provider,
        model="m",
        cost_micros_usd=1,
        has_c2pa=False,
        attempts=1,
    )


async def test_the_router_prefers_the_photographic_provider_and_fails_over() -> None:
    openai = StubGenerator("openai", generated("openai"))
    flux = StubGenerator("bfl", ImageUnavailableError())
    router = ImageRouter([openai, flux], photographic="bfl")

    image = await router.generate(REQUEST, call_context())

    assert image.provider == "openai"
    assert (len(flux.calls), len(openai.calls)) == (1, 1)
    illustration = ImageRequest("p", "16:9", photographic=False, safety_identifier="u")
    assert [generator.name for generator in router.ordered(photographic=illustration.photographic)] == ["openai", "bfl"]


async def test_the_router_never_fails_over_on_a_block() -> None:
    blocked = StubGenerator("openai", ImageBlockedError("input"))
    other = StubGenerator("bfl", generated("bfl"))

    with pytest.raises(ImageBlockedError):
        await ImageRouter([blocked, other]).generate(REQUEST, call_context())

    assert other.calls == []


async def test_the_router_reports_unavailable_when_every_provider_fails() -> None:
    router = ImageRouter([StubGenerator("openai", ImageUnavailableError())])

    with pytest.raises(ImageUnavailableError):
        await router.generate(REQUEST, call_context())
    with pytest.raises(ImageUnavailableError):
        await ImageRouter([]).generate(REQUEST, call_context())


def test_the_router_validates_its_configuration() -> None:
    with pytest.raises(ValueError, match="unique"):
        ImageRouter([StubGenerator("a", generated("a")), StubGenerator("a", generated("a"))])
    with pytest.raises(ValueError, match="photographic"):
        ImageRouter([StubGenerator("a", generated("a"))], photographic="b")
