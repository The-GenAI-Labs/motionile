import base64
import io
import json
import struct
from typing import Any
from uuid import UUID

from PIL import Image

ACTOR = UUID("0199eb00-0000-7000-8000-00000000aa01")
GLB_JSON = 0x4E4F534A
GLB_BIN = 0x004E4942


def png_bytes(width: int = 8, height: int = 8, colour: tuple[int, int, int] = (40, 120, 200)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), colour).save(buffer, format="PNG")
    return buffer.getvalue()


def jpeg_bytes(width: int = 16, height: int = 8) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (90, 90, 90)).save(buffer, format="JPEG")
    return buffer.getvalue()


def padded(data: bytes, filler: bytes) -> bytes:
    return data + filler * (-len(data) % 4)


def glb(document: dict[str, Any], binary: bytes | None = None, *, extra_chunk: bool = False) -> bytes:
    encoded = padded(json.dumps(document, separators=(",", ":")).encode("utf-8"), b" ")
    chunks = struct.pack("<II", len(encoded), GLB_JSON) + encoded
    if binary is not None:
        body = padded(binary, b"\x00")
        chunks += struct.pack("<II", len(body), GLB_BIN) + body
    if extra_chunk:
        chunks += struct.pack("<II", 4, 0x12345678) + b"\x00\x00\x00\x00"
    return struct.pack("<4sII", b"glTF", 2, 12 + len(chunks)) + chunks


def triangle_document(binary_length: int, **extra: Any) -> dict[str, Any]:
    document: dict[str, Any] = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": 5126,
                "count": 3,
                "type": "VEC3",
                "min": [0, 0, 0],
                "max": [1, 1, 0],
            }
        ],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": 36}],
        "buffers": [{"byteLength": binary_length}],
    }
    document.update(extra)
    return document


def triangle_binary() -> bytes:
    return struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)


def triangle_glb(**extra: Any) -> bytes:
    binary = triangle_binary()
    return glb(triangle_document(len(binary), **extra), binary)


def textured_glb(image: bytes, mime_type: str = "image/png") -> bytes:
    positions = triangle_binary()
    binary = positions + padded(image, b"\x00")
    document = triangle_document(
        len(binary),
        bufferViews=[
            {"buffer": 0, "byteOffset": 0, "byteLength": len(positions)},
            {"buffer": 0, "byteOffset": len(positions), "byteLength": len(image)},
        ],
        images=[{"bufferView": 1, "mimeType": mime_type}],
        textures=[{"source": 0}],
        materials=[{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}],
    )
    return glb(document, binary)


def lottie_document(**overrides: Any) -> dict[str, Any]:
    document: dict[str, Any] = {
        "v": "5.7.4",
        "fr": 30,
        "ip": 0,
        "op": 60,
        "w": 200,
        "h": 200,
        "nm": "dot",
        "ddd": 0,
        "assets": [],
        "layers": [
            {
                "ddd": 0,
                "ind": 1,
                "ty": 4,
                "nm": "dot",
                "sr": 1,
                "ks": {
                    "o": {"a": 0, "k": 100},
                    "r": {"a": 0, "k": 0},
                    "p": {"a": 0, "k": [100, 100, 0]},
                    "a": {"a": 0, "k": [0, 0, 0]},
                    "s": {"a": 0, "k": [100, 100, 100]},
                },
                "ao": 0,
                "shapes": [
                    {"ty": "el", "p": {"a": 0, "k": [0, 0]}, "s": {"a": 0, "k": [80, 80]}, "nm": "circle"},
                    {"ty": "fl", "c": {"a": 0, "k": [1, 1, 1, 1]}, "o": {"a": 0, "k": 100}, "nm": "fill"},
                ],
                "ip": 0,
                "op": 60,
                "st": 0,
                "bm": 0,
            }
        ],
    }
    document.update(overrides)
    return document


def lottie_bytes(**overrides: Any) -> bytes:
    return json.dumps(lottie_document(**overrides)).encode("utf-8")


def data_uri(media_type: str, data: bytes) -> str:
    return f"data:{media_type};base64,{base64.b64encode(data).decode('ascii')}"
