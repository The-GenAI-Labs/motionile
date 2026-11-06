import base64
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

import httpx
import orjson
import pytest
from pydantic import SecretStr

from motionile.core.http.safe_client import OutboundRequestBlockedError, SafeResponse
from motionile.engine.safety import MODERATION_CATEGORIES
from motionile.engine.safety.moderation import (
    FAKE_MODERATION_MODEL,
    MAX_IMAGE_BYTES,
    UNAVAILABLE_MARKER,
    FakeModerator,
    OpenAiModerationConfig,
    OpenAiModerator,
)

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures" / "safety" / "openai_moderation"
URL = "https://api.openai.com/v1/moderations"


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def response(status: int, content: bytes = b"{}", headers: Mapping[str, str] | None = None) -> SafeResponse:
    return SafeResponse(status, httpx.Headers(dict(headers or {})), content, URL)


@dataclass
class ScriptedHttp:
    replies: list[SafeResponse | Exception]
    requests: list[tuple[str, str, Mapping[str, str], bytes | None]] = field(
        default_factory=list[tuple[str, str, Mapping[str, str], bytes | None]]
    )

    async def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        content: bytes | None = None,
        max_bytes: int | None = None,
    ) -> SafeResponse:
        del max_bytes
        self.requests.append((method, url, dict(headers or {}), content))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    def body(self, index: int = 0) -> dict[str, object]:
        content = self.requests[index][3]
        assert content is not None
        loaded: dict[str, object] = orjson.loads(content)
        return loaded

    def inputs(self, index: int = 0) -> list[object]:
        value = self.body(index)["input"]
        assert isinstance(value, list)
        return cast("list[object]", value)


@dataclass
class Sleeps:
    delays: list[float] = field(default_factory=list[float])

    async def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)


def moderator(http: ScriptedHttp, sleeps: Sleeps | None = None, *, batch: int = 8) -> OpenAiModerator:
    settings = OpenAiModerationConfig(api_key=SecretStr("sk-test"), max_texts_per_request=batch)
    return OpenAiModerator(http, settings, sleep=sleeps or Sleeps())


async def test_texts_are_posted_with_the_pinned_model_and_parsed() -> None:
    http = ScriptedHttp([response(200, fixture("text_batch_two.json"))])

    results = await moderator(http).moderate_texts(["fine", "you are awful"])

    method, url, headers, _ = http.requests[0]
    assert (method, url) == ("POST", URL)
    assert headers["Authorization"] == "Bearer sk-test"
    assert http.body() == {"model": "omni-moderation-2024-09-26", "input": ["fine", "you are awful"]}
    assert [result.flagged for result in results] == [False, True]
    assert results[1].scores["harassment"] == 0.91
    assert results[1].request_id == "modr-0002"
    assert results[1].model == "omni-moderation-2024-09-26"
    assert set(results[0].scores) == set(MODERATION_CATEGORIES)


async def test_texts_are_batched_per_request() -> None:
    http = ScriptedHttp([response(200, fixture("text_batch_two.json")), response(200, fixture("text_benign.json"))])

    results = await moderator(http, batch=2).moderate_texts(["a", "b", "c"])

    assert len(results) == 3
    assert [len(http.inputs(0)), len(http.inputs(1))] == [2, 1]


async def test_unknown_categories_are_dropped() -> None:
    http = ScriptedHttp([response(200, fixture("text_unknown_category.json"))])

    (result,) = await moderator(http).moderate_texts(["text"])

    assert "future/category" not in result.scores


async def test_images_are_sent_as_one_base64_data_url_with_an_optional_caption() -> None:
    http = ScriptedHttp(
        [response(200, fixture("image_sexual.json")), response(200, fixture("image_with_caption_benign.json"))]
    )
    service = moderator(http)

    flagged = await service.moderate_image(b"\x89PNG-bytes", "image/png", None)
    captioned = await service.moderate_image(b"\x89PNG-bytes", "image/png", "a diagram")

    parts = http.inputs(0)
    encoded = base64.b64encode(b"\x89PNG-bytes").decode("ascii")
    assert parts == [{"type": "image_url", "image_url": {"url": f"data:image/png;base64,{encoded}"}}]
    assert http.inputs(1)[0] == {"type": "text", "text": "a diagram"}
    assert flagged.scores["sexual"] == 0.88
    assert flagged.applied_types["sexual"] == ("image",)
    assert captioned.available


async def test_images_that_cannot_be_sent_are_unavailable_without_a_request() -> None:
    http = ScriptedHttp([])
    service = moderator(http)

    assert not (await service.moderate_image(b"", "image/png", None)).available
    assert not (await service.moderate_image(b"x" * (MAX_IMAGE_BYTES + 1), "image/png", None)).available
    assert not (await service.moderate_image(b"x", "image/svg+xml", None)).available
    assert http.requests == []


async def test_rate_limits_and_server_errors_are_retried_with_bounded_backoff() -> None:
    sleeps = Sleeps()
    http = ScriptedHttp(
        [
            response(429, headers={"retry-after": "30"}),
            response(503),
            response(200, fixture("text_benign.json")),
        ]
    )

    (result,) = await moderator(http, sleeps).moderate_texts(["hello"])

    assert result.available
    assert sleeps.delays == [8.0, 1.0]


async def test_exhausted_retries_fail_as_unavailable() -> None:
    sleeps = Sleeps()
    http = ScriptedHttp([response(500), httpx.ConnectError("down"), TimeoutError()])

    results = await moderator(http, sleeps).moderate_texts(["a", "b"])

    assert [result.available for result in results] == [False, False]
    assert len(sleeps.delays) == 2


@pytest.mark.parametrize(
    "reply",
    [
        response(401),
        response(400),
        response(200, b"not json"),
        response(200, b'{"model": "m", "results": []}'),
        response(200, fixture("text_batch_two.json")),
        OutboundRequestBlockedError("host"),
    ],
)
async def test_permanent_failures_and_bad_bodies_are_unavailable_never_raised(reply: SafeResponse | Exception) -> None:
    http = ScriptedHttp([reply])

    (result,) = await moderator(http).moderate_texts(["one"])

    assert not result.available
    assert len(http.requests) == 1


async def test_scores_out_of_range_are_refused() -> None:
    body = orjson.loads(fixture("text_benign.json"))
    body["results"][0]["category_scores"]["hate"] = 1.5
    http = ScriptedHttp([response(200, orjson.dumps(body))])

    (result,) = await moderator(http).moderate_texts(["one"])

    assert not result.available


def test_the_api_key_is_never_in_the_representation() -> None:
    service = moderator(ScriptedHttp([]))

    assert "sk-test" not in repr(service)
    assert "sk-test" not in repr(OpenAiModerationConfig(api_key=SecretStr("sk-test")))


def test_invalid_configuration_is_refused() -> None:
    with pytest.raises(ValueError, match="positive"):
        OpenAiModerationConfig(api_key=SecretStr("k"), attempts=0)


async def test_the_fake_scores_marked_text_and_images_deterministically() -> None:
    fake = FakeModerator()

    benign, marked, unavailable = await fake.moderate_texts(
        ["hello", "mo-fake-moderation:hate:850 text", UNAVAILABLE_MARKER]
    )
    image = await fake.moderate_image(b"bytes mo-fake-moderation:sexual:900", "image/png", None)
    text_only_on_image = await fake.moderate_image(b"mo-fake-moderation:hate:900", "image/png", None)

    assert benign.available
    assert not benign.flagged
    assert benign.model == FAKE_MODERATION_MODEL
    assert marked.scores["hate"] == 0.85
    assert marked.flagged
    assert not unavailable.available
    assert image.scores["sexual"] == 0.9
    assert "hate" not in text_only_on_image.scores
    assert (await fake.moderate_texts(["hello"]))[0].request_id == benign.request_id
