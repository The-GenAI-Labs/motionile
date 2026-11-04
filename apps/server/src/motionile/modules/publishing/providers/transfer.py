import asyncio
import base64
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping

from pydantic import SecretStr

from motionile.modules.publishing.providers.base import MediaStream
from motionile.modules.publishing.providers.errors import ProviderCallError

type Sleeper = Callable[[float], Awaitable[None]]

BEARER_PREFIX = "Bearer "
MEDIA_SHORT_CODE = "media_shorter_than_declared"


async def pause(seconds: float) -> None:
    await asyncio.sleep(seconds)


def bearer_header(token: SecretStr) -> dict[str, str]:
    return {"Authorization": f"{BEARER_PREFIX}{token.get_secret_value()}"}


def basic_header(identifier: str, secret: SecretStr) -> dict[str, str]:
    raw = f"{identifier}:{secret.get_secret_value()}".encode()
    return {"Authorization": f"Basic {base64.b64encode(raw).decode()}"}


async def read_range(source: MediaStream, offset: int, length: int) -> bytes:
    collected = bytearray()
    iterator = source.open(offset)
    try:
        async for part in iterator:
            collected.extend(part)
            if len(collected) >= length:
                break
    finally:
        if isinstance(iterator, AsyncGenerator):
            await iterator.aclose()
    if len(collected) < length:
        raise ProviderCallError(
            "The media is shorter than its declared size.", status_code=400, platform_code=MEDIA_SHORT_CODE
        )
    return bytes(collected[:length])


def multipart_body(boundary: str, fields: Mapping[str, str], file_field: str, content_type: str, data: bytes) -> bytes:
    lines: list[bytes] = []
    for name, value in fields.items():
        lines.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    lines.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{file_field}"; filename="chunk"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode()
    )
    lines.append(data)
    lines.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(lines)
