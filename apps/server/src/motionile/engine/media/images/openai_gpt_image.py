from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final, Literal, cast

from pydantic import SecretStr

from motionile.engine.ai.job_options import AspectName
from motionile.engine.ai.llm import litellm_gateway as gateway
from motionile.engine.ai.llm.images import ImageBlockedError, ImageProviderError, ImageRequest, RenderedImage

PROVIDER_NAME: Final = "openai"
OPENAI_SIZES: Final[Mapping[AspectName, str]] = {"16:9": "1536x864", "9:16": "864x1536", "1:1": "1024x1024"}
MODERATION_STAGES: Final = frozenset({"input", "output", "unknown"})

type OpenAiQuality = Literal["low", "medium", "high"]
type OpenAiOutputFormat = Literal["webp", "jpeg", "png"]


@dataclass(frozen=True, slots=True)
class OpenAiImageConfig:
    api_key: SecretStr = field(repr=False)
    model: str
    quality: OpenAiQuality = "medium"
    output_format: OpenAiOutputFormat = "webp"
    output_compression: int = 85
    background: Literal["opaque"] = "opaque"
    moderation: Literal["auto"] = "auto"
    send_safety_identifier: bool = False

    def __post_init__(self) -> None:
        if not 0 <= self.output_compression <= 100:  # noqa: PLR2004
            raise ValueError("output_compression must be between 0 and 100")


def moderation_stage(error: BaseException) -> str | None:
    body: object = getattr(error, "body", None)
    if not isinstance(body, dict):
        return None
    payload = cast("dict[str, object]", body)
    nested: object = payload.get("error", payload)
    if not isinstance(nested, dict):
        return None
    details: object = cast("dict[str, object]", nested).get("moderation_details")
    if not isinstance(details, dict):
        return None
    stage: object = cast("dict[str, object]", details).get("moderation_stage")
    return stage if isinstance(stage, str) and stage in MODERATION_STAGES else None


class OpenAiGptImageBackend:
    def __init__(self, config: OpenAiImageConfig) -> None:
        self._config = config

    def __repr__(self) -> str:
        return f"OpenAiGptImageBackend(model={self._config.model!r})"

    @property
    def provider(self) -> str:
        return PROVIDER_NAME

    @property
    def model(self) -> str:
        return self._config.model

    def settings_for(self, request: ImageRequest) -> gateway.ImageSettings:
        config = self._config
        return gateway.ImageSettings(
            size=OPENAI_SIZES[request.aspect],
            quality=config.quality,
            output_format=config.output_format,
            output_compression=config.output_compression,
            background=config.background,
            moderation=config.moderation,
            user=request.safety_identifier if config.send_safety_identifier else None,
        )

    async def render(self, request: ImageRequest, timeout_seconds: float) -> RenderedImage:
        try:
            completion = await gateway.generate_image(
                model=self._config.model,
                prompt=request.prompt,
                settings=self.settings_for(request),
                timeout_seconds=timeout_seconds,
                api_key=self._config.api_key.get_secret_value(),
            )
        except Exception as error:
            if gateway.is_moderation_block(error):
                raise ImageBlockedError(moderation_stage(error)) from None
            kind = gateway.classify_failure(error)
            if kind is None:
                raise
            raise ImageProviderError(kind, type(error).__name__) from None
        return RenderedImage(
            data=completion.data,
            input_tokens=completion.input_tokens or 0,
            output_tokens=completion.output_tokens or 0,
            cost_micros_usd=completion.cost_micros_usd,
            embeds_content_credentials=True,
        )
