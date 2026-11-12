import hashlib
import io
import json
import math
import struct
from collections.abc import Iterable, Mapping, Sequence

from PIL import Image
from pydantic import JsonValue

from motionile.engine.render.models import Aspect
from motionile.engine.render.runtime import RuntimeVersion
from motionile.engine.render.runtime.libraries import LibraryTag, load_library_registry
from motionile.engine.render.sandbox import PageSpec, RuntimeAssetPayload, SandboxPage
from motionile.engine.render.synthetic import SyntheticScene, build_synthetic_narration

RUNTIME_URL = RuntimeVersion.V1_2.base_url
SEED = 20261108
CLOCK_BASE_MS = 1_700_000_001_000
SAMPLE_TIMES_MS = (0, 1500, 600, 1500, 0)
NARRATION = build_synthetic_narration([SyntheticScene("main", "one two three four five six seven eight nine ten")])
GLB_MAGIC = 0x46546C67
GLB_JSON_CHUNK = 0x4E4F534A
GLB_BIN_CHUNK = 0x004E4942
FLOAT = 5126
UNSIGNED_SHORT = 5123
LINEAR = 9729

LOTTIE_DOT: dict[str, JsonValue] = {
    "v": "5.7.0",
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
            "nm": "shape",
            "sr": 1,
            "ip": 0,
            "op": 60,
            "st": 0,
            "bm": 0,
            "ks": {
                "o": {"a": 0, "k": 100},
                "r": {"a": 0, "k": 0},
                "p": {
                    "a": 1,
                    "k": [
                        {"t": 0, "s": [20, 100, 0], "i": {"x": [0.5], "y": [0.5]}, "o": {"x": [0.5], "y": [0.5]}},
                        {"t": 59, "s": [180, 100, 0]},
                    ],
                },
                "a": {"a": 0, "k": [0, 0, 0]},
                "s": {"a": 0, "k": [100, 100, 100]},
            },
            "shapes": [
                {
                    "ty": "gr",
                    "it": [
                        {"ty": "el", "p": {"a": 0, "k": [0, 0]}, "s": {"a": 0, "k": [40, 40]}, "nm": "dot"},
                        {
                            "ty": "fl",
                            "c": {"a": 0, "k": [1, 0.5, 0.2, 1]},
                            "o": {"a": 0, "k": 100},
                            "r": 1,
                            "nm": "fill",
                        },
                        {
                            "ty": "tr",
                            "p": {"a": 0, "k": [0, 0]},
                            "a": {"a": 0, "k": [0, 0]},
                            "s": {"a": 0, "k": [100, 100]},
                            "r": {"a": 0, "k": 0},
                            "o": {"a": 0, "k": 100},
                        },
                    ],
                }
            ],
        }
    ],
}


def tag_markup(tags: Iterable[LibraryTag], element: str) -> str:
    if element == "link":
        return "".join(
            f'<link rel="stylesheet" href="{tag.url}" integrity="{tag.integrity}" crossorigin="anonymous">'
            for tag in tags
        )
    return "".join(
        f'<script src="{tag.url}" integrity="{tag.integrity}" crossorigin="anonymous"></script>' for tag in tags
    )


def composition(
    build: str,
    *,
    libraries: Sequence[str] = (),
    components: Sequence[Mapping[str, JsonValue]] = (),
    head: str = "",
    before_runtime: str = "",
) -> str:
    registry = load_library_registry()
    names = ["gsap", *libraries]
    scene = (
        f'{{ id: "main", libraries: {json.dumps(list(libraries))}, components: {json.dumps(list(components))}, '
        f"build(ctx) {{ {build} }} }}"
    )
    return (
        "<!doctype html><html><head>"
        f'<link rel="stylesheet" href="{RUNTIME_URL}base.css">'
        f"{tag_markup(registry.style_tags(names), 'link')}{before_runtime}"
        f'<script src="{RUNTIME_URL}motionile.js"></script>'
        f"{tag_markup(registry.script_tags(names), 'script')}{head}</head>"
        f'<body><main class="mo-stage"><section class="mo-scene" data-scene="main"></section></main>'
        f'<script>Motionile.composition({{ aspects: ["16:9", "9:16", "1:1"], scenes: [{scene}] }});</script>'
        "</body></html>"
    )


def solid_png(color: tuple[int, int, int], size: int = 64) -> bytes:
    image = Image.new("RGB", (size, size), color)
    for x in range(size // 2):
        for y in range(size // 2):
            image.putpixel((x, y), (255, 255, 255))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def padded(data: bytes, filler: bytes) -> bytes:
    return data + filler * ((4 - len(data) % 4) % 4)


def textured_quad_glb() -> bytes:
    half = math.sqrt(0.5)
    chunks = [
        struct.pack("<12f", -1, -1, 0, 1, -1, 0, 1, 1, 0, -1, 1, 0),
        struct.pack("<8f", 0, 1, 1, 1, 1, 0, 0, 0),
        padded(struct.pack("<6H", 0, 1, 2, 0, 2, 3), b"\x00"),
        struct.pack("<2f", 0, 2),
        struct.pack("<8f", 0, 0, 0, 1, 0, half, 0, half),
        padded(solid_png((200, 40, 40)), b"\x00"),
    ]
    views: list[JsonValue] = []
    offset = 0
    for chunk in chunks:
        views.append({"buffer": 0, "byteOffset": offset, "byteLength": len(chunk)})
        offset += len(chunk)
    binary = b"".join(chunks)
    document: dict[str, JsonValue] = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 1}, "indices": 2, "material": 0}]}],
        "materials": [
            {"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicFactor": 0}, "doubleSided": True}
        ],
        "textures": [{"sampler": 0, "source": 0}],
        "samplers": [{"magFilter": LINEAR, "minFilter": LINEAR}],
        "images": [{"bufferView": 5, "mimeType": "image/png"}],
        "animations": [
            {
                "name": "spin",
                "channels": [{"sampler": 0, "target": {"node": 0, "path": "rotation"}}],
                "samplers": [{"input": 3, "output": 4, "interpolation": "LINEAR"}],
            }
        ],
        "accessors": [
            {"bufferView": 0, "componentType": FLOAT, "count": 4, "type": "VEC3", "min": [-1, -1, 0], "max": [1, 1, 0]},
            {"bufferView": 1, "componentType": FLOAT, "count": 4, "type": "VEC2"},
            {"bufferView": 2, "componentType": UNSIGNED_SHORT, "count": 6, "type": "SCALAR"},
            {"bufferView": 3, "componentType": FLOAT, "count": 2, "type": "SCALAR", "min": [0], "max": [2]},
            {"bufferView": 4, "componentType": FLOAT, "count": 2, "type": "VEC4"},
        ],
        "bufferViews": views,
        "buffers": [{"byteLength": len(binary)}],
    }
    json_chunk = padded(json.dumps(document).encode("utf-8"), b" ")
    bin_chunk = padded(binary, b"\x00")
    total = 12 + 8 + len(json_chunk) + 8 + len(bin_chunk)
    return b"".join(
        (
            struct.pack("<III", GLB_MAGIC, 2, total),
            struct.pack("<II", len(json_chunk), GLB_JSON_CHUNK),
            json_chunk,
            struct.pack("<II", len(bin_chunk), GLB_BIN_CHUNK),
            bin_chunk,
        )
    )


def runtime_assets() -> dict[str, RuntimeAssetPayload]:
    return {
        "dot": RuntimeAssetPayload("lottie", "application/json", json.dumps(LOTTIE_DOT).encode("utf-8")),
        "quad": RuntimeAssetPayload("gltf", "model/gltf-binary", textured_quad_glb()),
        "grid": RuntimeAssetPayload("texture", "image/png", solid_png((40, 120, 220))),
    }


def page_spec(html: str, aspect: Aspect = Aspect.LANDSCAPE) -> PageSpec:
    return PageSpec(html=html, narration=NARRATION, aspect=aspect, seed=SEED, runtime_assets=runtime_assets())


async def frame_hashes(page: SandboxPage, times_ms: Sequence[int] = SAMPLE_TIMES_MS) -> list[str]:
    return [hashlib.sha256(await page.capture_at(time_ms)).hexdigest() for time_ms in times_ms]
