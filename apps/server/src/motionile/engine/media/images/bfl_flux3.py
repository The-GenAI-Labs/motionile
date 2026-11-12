import asyncio
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from http import HTTPStatus
from typing import Final, Literal, cast

import httpx
from pydantic import SecretStr

from motionile.core.http.safe_client import SafeHttpClient
from motionile.engine.ai.job_options import AspectName
from motionile.engine.ai.llm.images import ImageBlockedError, ImageProviderError, ImageRequest, RenderedImage
from motionile.engine.ai.llm.litellm_client import Sleep
from motionile.engine.ai.llm.litellm_gateway import FailureKind
from motionile.engine.media.transport import JsonObject, MediaHttp, MediaHttpError, host_matches

PROVIDER_NAME: Final = "bfl"
DEFAULT_MODEL: Final = "flux-3-image"
BFL_HOST_SUFFIXES: Final = (".bfl.ai",)
DELIVERY_PREFIX: Final = "delivery."
BFL_ASPECTS: Final[Mapping[AspectName, str]] = {"16:9": "16:9", "9:16": "9:16", "1:1": "1:1"}
PENDING_STATUSES: Final = frozenset({"Pending", "Reasoning", "Generating"})
READY_STATUS: Final = "Ready"
MODERATED_STAGES: Final[Mapping[str, str]] = {"Request Moderated": "input", "Content Moderated": "output"}
MAX_USER_CHARACTERS: Final = 256


@dataclass(frozen=True, slots=True)
class BflConfig:
    api_key: SecretStr = field(repr=False)
    base_url: str = "https://api.bfl.ai"
    model: str = DEFAULT_MODEL
    resolution: Literal["768sq", "1k"] = "1k"
    safety_tolerance: Literal[0, 1] = 0
    poll_interval_seconds: float = 1.5
    max_wait_seconds: float = 120.0
    cost_micros_per_image: int = 48_000
    max_image_bytes: int = 20 * 1024 * 1024

    @property
    def max_polls(self) -> int:
        return max(1, math.ceil(self.max_wait_seconds / self.poll_interval_seconds))


def is_polling_url(url: object) -> bool:
    if not isinstance(url, str) or not host_matches(url, BFL_HOST_SUFFIXES):
        return False
    return not httpx.URL(url).host.lower().startswith(DELIVERY_PREFIX)


def is_delivery_url(url: object) -> bool:
    return isinstance(url, str) and host_matches(url, BFL_HOST_SUFFIXES)


def sample_url(body: JsonObject) -> str:
    result: object = body.get("result")
    sample: object = cast("dict[str, object]", result).get("sample") if isinstance(result, dict) else None
    if not is_delivery_url(sample):
        raise ImageProviderError(FailureKind.PERMANENT, "bfl_sample_url_invalid")
    return cast("str", sample)


class BflFlux3Backend:
    def __init__(self, http: SafeHttpClient, config: BflConfig, *, sleep: Sleep = asyncio.sleep) -> None:
        self._http = MediaHttp(http, PROVIDER_NAME)
        self._config = config
        self._sleep = sleep

    def __repr__(self) -> str:
        return f"BflFlux3Backend(model={self._config.model!r})"

    @property
    def provider(self) -> str:
        return PROVIDER_NAME

    @property
    def model(self) -> str:
        return self._config.model

    def _key_headers(self) -> dict[str, str]:
        return {"x-key": self._config.api_key.get_secret_value(), "Accept": "application/json"}

    def request_body(self, request: ImageRequest) -> dict[str, object]:
        return {
            "prompt": request.prompt,
            "aspect_ratio": BFL_ASPECTS[request.aspect],
            "resolution": self._config.resolution,
            "safety_tolerance": self._config.safety_tolerance,
            "grounding": False,
            "user": request.safety_identifier[:MAX_USER_CHARACTERS],
        }

    async def render(self, request: ImageRequest, timeout_seconds: float) -> RenderedImage:
        del timeout_seconds
        polling_url = await self._submit(request)
        sample = await self._poll(polling_url)
        data = await self._download(sample)
        return RenderedImage(
            data=data,
            input_tokens=0,
            output_tokens=0,
            cost_micros_usd=self._config.cost_micros_per_image,
            embeds_content_credentials=True,
        )

    async def _submit(self, request: ImageRequest) -> str:
        url = f"{self._config.base_url.rstrip('/')}/v1/{self._config.model}"
        try:
            body, _ = await self._http.json(
                "POST", url, headers=self._key_headers(), json_body=self.request_body(request)
            )
        except MediaHttpError as error:
            raise ImageProviderError(error.kind, error.reason) from None
        polling_url = body.get("polling_url")
        if not is_polling_url(polling_url):
            raise ImageProviderError(FailureKind.PERMANENT, "bfl_polling_url_invalid")
        return cast("str", polling_url)

    async def _poll(self, polling_url: str) -> str:
        for _ in range(self._config.max_polls):
            await self._sleep(self._config.poll_interval_seconds)
            try:
                body, _ = await self._http.json(
                    "GET",
                    polling_url,
                    headers=self._key_headers(),
                    accepted_statuses=(HTTPStatus.SERVICE_UNAVAILABLE,),
                )
            except MediaHttpError as error:
                if error.kind is FailureKind.PERMANENT:
                    raise ImageProviderError(FailureKind.PERMANENT, error.reason) from None
                continue
            status = body.get("status")
            if status == READY_STATUS:
                return sample_url(body)
            if isinstance(status, str) and status in MODERATED_STAGES:
                raise ImageBlockedError(MODERATED_STAGES[status])
            if not (isinstance(status, str) and status in PENDING_STATUSES):
                raise ImageProviderError(FailureKind.PERMANENT, "bfl_task_failed")
        raise ImageProviderError(FailureKind.PERMANENT, "bfl_poll_deadline")

    async def _download(self, sample: str) -> bytes:
        try:
            response = await self._http.request(
                "GET", sample, headers={"Accept": "image/*"}, max_bytes=self._config.max_image_bytes
            )
        except MediaHttpError as error:
            raise ImageProviderError(FailureKind.PERMANENT, error.reason) from None
        if not response.content:
            raise ImageProviderError(FailureKind.PERMANENT, "bfl_sample_empty")
        return response.content
