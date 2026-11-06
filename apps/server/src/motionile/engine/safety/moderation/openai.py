import asyncio
import base64
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import batched
from typing import Final, Protocol

import httpx
import orjson
import structlog
from pydantic import SecretStr, ValidationError

from motionile.core.http.safe_client import OutboundRequestBlockedError, ResponseTooLargeError, SafeResponse
from motionile.engine.safety.moderation.models import ModerationResponse
from motionile.engine.safety.types import ModerationScores

PROVIDER_NAME: Final = "openai"
DEFAULT_MODEL: Final = "omni-moderation-2024-09-26"
DEFAULT_BASE_URL: Final = "https://api.openai.com"
MODERATIONS_PATH: Final = "/v1/moderations"
MAX_IMAGE_BYTES: Final = 20 * 1024 * 1024
IMAGE_MEDIA_TYPES: Final = frozenset({"image/png", "image/jpeg", "image/webp", "image/gif"})
RETRYABLE_STATUSES: Final = frozenset({408, 409, 429, 500, 502, 503, 504})
SUCCESS: Final = 200
MAX_RESPONSE_BYTES: Final = 1024 * 1024
MAX_RETRY_AFTER_SECONDS: Final = 8.0

type Sleep = Callable[[float], Awaitable[None]]
type JsonBody = dict[str, object]

logger = structlog.get_logger(__name__)


class ModerationHttp(Protocol):
    async def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        content: bytes | None = None,
        max_bytes: int | None = None,
    ) -> SafeResponse: ...


@dataclass(frozen=True, slots=True)
class OpenAiModerationConfig:
    api_key: SecretStr = field(repr=False)
    model: str = DEFAULT_MODEL
    base_url: str = DEFAULT_BASE_URL
    timeout_seconds: float = 20.0
    attempts: int = 3
    base_delay_seconds: float = 0.5
    max_texts_per_request: int = 8

    def __post_init__(self) -> None:
        if self.attempts < 1 or self.max_texts_per_request < 1 or self.timeout_seconds <= 0:
            raise ValueError("moderation attempts, batch size and timeout must be positive")


def retry_after(response: SafeResponse, fallback: float) -> float:
    value = response.headers.get("retry-after")
    try:
        seconds = float(value) if value is not None else fallback
    except ValueError:
        seconds = fallback
    return min(max(seconds, 0.0), MAX_RETRY_AFTER_SECONDS)


def image_data_url(data: bytes, media_type: str) -> str:
    return f"data:{media_type};base64,{base64.b64encode(data).decode('ascii')}"


class OpenAiModerator:
    def __init__(self, http: ModerationHttp, config: OpenAiModerationConfig, *, sleep: Sleep = asyncio.sleep) -> None:
        self._http = http
        self._config = config
        self._sleep = sleep
        self._url = config.base_url.rstrip("/") + MODERATIONS_PATH

    def __repr__(self) -> str:
        return f"OpenAiModerator(model={self._config.model!r})"

    @property
    def name(self) -> str:
        return PROVIDER_NAME

    @property
    def model(self) -> str:
        return self._config.model

    async def moderate_texts(self, texts: Sequence[str]) -> list[ModerationScores]:
        results: list[ModerationScores] = []
        for batch in batched(texts, self._config.max_texts_per_request, strict=False):
            scores = await self.post({"model": self._config.model, "input": list(batch)}, expected=len(batch))
            if scores is None:
                return [ModerationScores.unavailable(self._config.model) for _ in texts]
            results.extend(scores)
        return results

    async def moderate_image(self, data: bytes, media_type: str, caption: str | None) -> ModerationScores:
        if not data or len(data) > MAX_IMAGE_BYTES or media_type not in IMAGE_MEDIA_TYPES:
            logger.info("safety.moderation_image_refused", media_type=media_type, size=len(data))
            return ModerationScores.unavailable(self._config.model)
        parts: list[JsonBody] = [{"type": "text", "text": caption}] if caption else []
        parts.append({"type": "image_url", "image_url": {"url": image_data_url(data, media_type)}})
        scores = await self.post({"model": self._config.model, "input": parts}, expected=1)
        return scores[0] if scores is not None else ModerationScores.unavailable(self._config.model)

    async def post(self, body: JsonBody, *, expected: int) -> list[ModerationScores] | None:
        content = orjson.dumps(body)
        headers = {
            "Authorization": f"Bearer {self._config.api_key.get_secret_value()}",
            "Content-Type": "application/json",
        }
        for attempt in range(1, self._config.attempts + 1):
            delay = self._config.base_delay_seconds * 2 ** (attempt - 1)
            try:
                async with asyncio.timeout(self._config.timeout_seconds):
                    response = await self._http.request(
                        "POST", self._url, headers=headers, content=content, max_bytes=MAX_RESPONSE_BYTES
                    )
            except (TimeoutError, httpx.TransportError):
                logger.info("safety.moderation_transient", attempt=attempt)
            except (OutboundRequestBlockedError, ResponseTooLargeError, httpx.HTTPError):
                logger.warning("safety.moderation_unavailable", reason="request_failed")
                return None
            else:
                if response.status_code == SUCCESS:
                    return self.parse(response, expected)
                if response.status_code not in RETRYABLE_STATUSES:
                    logger.warning("safety.moderation_unavailable", status=response.status_code)
                    return None
                delay = retry_after(response, delay)
                logger.info("safety.moderation_transient", attempt=attempt, status=response.status_code)
            if attempt < self._config.attempts:
                await self._sleep(delay)
        logger.warning("safety.moderation_unavailable", reason="attempts_exhausted")
        return None

    @staticmethod
    def parse(response: SafeResponse, expected: int) -> list[ModerationScores] | None:
        try:
            parsed = ModerationResponse.model_validate(response.json())
        except (ValidationError, orjson.JSONDecodeError):
            logger.warning("safety.moderation_unavailable", reason="response_invalid")
            return None
        if len(parsed.results) != expected:
            logger.warning("safety.moderation_unavailable", reason="result_count_mismatch")
            return None
        return parsed.all_scores()
