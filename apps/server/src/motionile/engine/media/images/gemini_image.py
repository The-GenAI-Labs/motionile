import base64
import binascii
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final, Literal, cast

from pydantic import SecretStr

from motionile.core.http.safe_client import SafeHttpClient
from motionile.engine.ai.job_options import AspectName
from motionile.engine.ai.llm.images import ImageBlockedError, ImageProviderError, ImageRequest, RenderedImage
from motionile.engine.ai.llm.litellm_gateway import FailureKind
from motionile.engine.media.transport import JsonObject, MediaHttp, MediaHttpError

PROVIDER_NAME: Final = "gemini"
DEFAULT_MODEL: Final = "gemini-3.1-flash-lite-image"
GEMINI_ASPECTS: Final[Mapping[AspectName, str]] = {"16:9": "16:9", "9:16": "9:16", "1:1": "1:1"}
MODEL_OUTPUT_STEP: Final = "model_output"
IMAGE_CONTENT: Final = "image"
MAX_IMAGE_BASE64_CHARS: Final = 64 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class GeminiImageConfig:
    api_key: SecretStr = field(repr=False)
    base_url: str = "https://generativelanguage.googleapis.com"
    model: str = DEFAULT_MODEL
    api_revision: str = "2026-05-20"
    image_size: Literal["1K"] = "1K"
    mime_type: Literal["image/jpeg", "image/png"] = "image/jpeg"
    cost_micros_per_image: int = 33_600


def image_blocks(body: JsonObject) -> list[Mapping[str, object]]:
    steps: object = body.get("steps")
    if not isinstance(steps, list):
        return []
    blocks: list[Mapping[str, object]] = []
    for step in cast("list[object]", steps):
        if not isinstance(step, dict):
            continue
        typed = cast("dict[str, object]", step)
        content: object = typed.get("content")
        if typed.get("type") != MODEL_OUTPUT_STEP or not isinstance(content, list):
            continue
        for block in cast("list[object]", content):
            if isinstance(block, dict) and cast("dict[str, object]", block).get("type") == IMAGE_CONTENT:
                blocks.append(cast("dict[str, object]", block))
    return blocks


def last_image(body: JsonObject) -> bytes:
    blocks = image_blocks(body)
    if not blocks:
        raise ImageBlockedError("unknown")
    raw = blocks[-1].get("data")
    if not isinstance(raw, str) or not raw or len(raw) > MAX_IMAGE_BASE64_CHARS:
        raise ImageProviderError(FailureKind.PERMANENT, "gemini_image_missing")
    try:
        return base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        raise ImageProviderError(FailureKind.PERMANENT, "gemini_image_malformed") from None


class GeminiImageBackend:
    def __init__(self, http: SafeHttpClient, config: GeminiImageConfig) -> None:
        self._http = MediaHttp(http, PROVIDER_NAME)
        self._config = config

    def __repr__(self) -> str:
        return f"GeminiImageBackend(model={self._config.model!r})"

    @property
    def provider(self) -> str:
        return PROVIDER_NAME

    @property
    def model(self) -> str:
        return self._config.model

    def request_body(self, request: ImageRequest) -> dict[str, object]:
        return {
            "model": self._config.model,
            "input": [{"type": "text", "text": request.prompt}],
            "response_format": {
                "type": "image",
                "mime_type": self._config.mime_type,
                "aspect_ratio": GEMINI_ASPECTS[request.aspect],
                "image_size": self._config.image_size,
            },
        }

    async def render(self, request: ImageRequest, timeout_seconds: float) -> RenderedImage:
        del timeout_seconds
        headers = {
            "x-goog-api-key": self._config.api_key.get_secret_value(),
            "Api-Revision": self._config.api_revision,
            "Accept": "application/json",
        }
        url = f"{self._config.base_url.rstrip('/')}/v1beta/interactions"
        try:
            body, _ = await self._http.json("POST", url, headers=headers, json_body=self.request_body(request))
        except MediaHttpError as error:
            raise ImageProviderError(error.kind, error.reason) from None
        return RenderedImage(
            data=last_image(body),
            input_tokens=0,
            output_tokens=0,
            cost_micros_usd=self._config.cost_micros_per_image,
            embeds_content_credentials=False,
        )
