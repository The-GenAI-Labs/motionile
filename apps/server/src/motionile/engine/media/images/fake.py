import hashlib
import io
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final

from PIL import Image, ImageDraw

from motionile.engine.ai.job_options import AspectName
from motionile.engine.ai.llm.images import ImageBlockedError, ImageProviderError, ImageRequest, RenderedImage
from motionile.engine.ai.llm.litellm_gateway import FailureKind

PROVIDER_NAME: Final = "fake"
DEFAULT_MODEL: Final = "fake-image-1"
BLOCKED_MARKER: Final = "[fake-image-blocked]"
UNAVAILABLE_MARKER: Final = "[fake-image-unavailable]"
FAKE_SIZES: Final[Mapping[AspectName, tuple[int, int]]] = {"16:9": (640, 360), "9:16": (360, 640), "1:1": (512, 512)}
FAKE_WEBP_QUALITY: Final = 80
BANDS: Final = 8


def fake_image_bytes(seed: str, aspect: AspectName) -> bytes:
    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    width, height = FAKE_SIZES[aspect]
    image = Image.new("RGB", (width, height), (digest[0], digest[1], digest[2]))
    draw = ImageDraw.Draw(image)
    band = max(1, width // BANDS)
    for index in range(BANDS):
        offset = 3 + index * 3
        colour = (digest[offset % 32], digest[(offset + 1) % 32], digest[(offset + 2) % 32])
        draw.rectangle((index * band, height // 3, (index + 1) * band, height), fill=colour)
    buffer = io.BytesIO()
    image.save(buffer, format="WEBP", quality=FAKE_WEBP_QUALITY)
    return buffer.getvalue()


@dataclass
class FakeImageBackend:
    provider_name: str = PROVIDER_NAME
    model_name: str = DEFAULT_MODEL
    cost_micros_per_image: int | None = 0
    prompts: list[str] = field(default_factory=list[str], repr=False)

    @property
    def provider(self) -> str:
        return self.provider_name

    @property
    def model(self) -> str:
        return self.model_name

    async def render(self, request: ImageRequest, timeout_seconds: float) -> RenderedImage:
        del timeout_seconds
        self.prompts.append(request.prompt)
        if BLOCKED_MARKER in request.prompt:
            raise ImageBlockedError("input")
        if UNAVAILABLE_MARKER in request.prompt:
            raise ImageProviderError(FailureKind.TRANSIENT, "fake_unavailable")
        return RenderedImage(
            data=fake_image_bytes(f"{len(self.prompts)}:{request.prompt}", request.aspect),
            input_tokens=0,
            output_tokens=0,
            cost_micros_usd=self.cost_micros_per_image,
            embeds_content_credentials=False,
        )
