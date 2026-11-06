from collections.abc import Sequence
from typing import Final, Protocol

import structlog

from motionile.engine.ai.llm.images import (
    GeneratedImage,
    ImageBlockedError,
    ImageGenerationError,
    ImageRequest,
    ImageUnavailableError,
)
from motionile.engine.ai.llm.models import CallContext

logger = structlog.get_logger(__name__)

PROMPT_MAX_CHARACTERS: Final = 4_000


class ImageGenerator(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def model(self) -> str: ...

    async def generate(self, request: ImageRequest, context: CallContext) -> GeneratedImage: ...


class ImageRouter:
    def __init__(self, generators: Sequence[ImageGenerator], *, photographic: str | None = None) -> None:
        names = [generator.name for generator in generators]
        if len(set(names)) != len(names):
            raise ValueError("image generators must have unique names")
        if photographic is not None and photographic not in names:
            raise ValueError("the photographic generator must be configured")
        self._generators = tuple(generators)
        self._photographic = photographic

    @property
    def configured(self) -> bool:
        return bool(self._generators)

    def ordered(self, *, photographic: bool) -> tuple[ImageGenerator, ...]:
        if not photographic or self._photographic is None:
            return self._generators
        preferred = tuple(generator for generator in self._generators if generator.name == self._photographic)
        rest = tuple(generator for generator in self._generators if generator.name != self._photographic)
        return preferred + rest

    async def generate(self, request: ImageRequest, context: CallContext) -> GeneratedImage:
        if len(request.prompt) > PROMPT_MAX_CHARACTERS:
            raise ImageUnavailableError("the image prompt is too long")
        for generator in self.ordered(photographic=request.photographic):
            try:
                return await generator.generate(request, context)
            except ImageBlockedError:
                raise
            except ImageGenerationError as error:
                logger.warning("image.provider_failed_over", provider=generator.name, code=error.code.value)
        raise ImageUnavailableError
