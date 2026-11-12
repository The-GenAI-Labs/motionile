import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Literal

type RuntimeAssetKind = Literal["lottie", "gltf", "texture", "environment"]

RUNTIME_ASSET_KINDS: Final[tuple[RuntimeAssetKind, ...]] = ("lottie", "gltf", "texture", "environment")
IMAGE_KINDS: Final[frozenset[RuntimeAssetKind]] = frozenset({"texture", "environment"})
LOTTIE_CONTENT_TYPE: Final = "application/json"
GLB_CONTENT_TYPE: Final = "model/gltf-binary"
PNG_CONTENT_TYPE: Final = "image/png"
JPEG_CONTENT_TYPE: Final = "image/jpeg"
WEBP_CONTENT_TYPE: Final = "image/webp"
IMAGE_CONTENT_TYPES: Final = frozenset({PNG_CONTENT_TYPE, JPEG_CONTENT_TYPE, WEBP_CONTENT_TYPE})
EXTENSIONS: Final[Mapping[str, str]] = {
    LOTTIE_CONTENT_TYPE: "json",
    GLB_CONTENT_TYPE: "glb",
    PNG_CONTENT_TYPE: "png",
    JPEG_CONTENT_TYPE: "jpg",
    WEBP_CONTENT_TYPE: "webp",
}
PREVIEW_EXTENSION: Final = "webp"
PREVIEW_CONTENT_TYPE: Final = WEBP_CONTENT_TYPE
SLUG_PATTERN: Final = r"^[a-z0-9]+(-[a-z0-9]+)*$"
SLUG_MAX_LENGTH: Final = 64
TAG_PATTERN: Final = SLUG_PATTERN
TAG_MAX_LENGTH: Final = 32
MAX_TAGS: Final = 12
SLUG_RE: Final = re.compile(SLUG_PATTERN)
CATALOG_LIMIT: Final = 200
MIB: Final = 1024 * 1024


@dataclass(frozen=True, slots=True)
class RuntimeAssetLimits:
    max_asset_bytes: int = 16 * MIB
    max_lottie_bytes: int = 4 * MIB
    max_image_bytes: int = 8 * MIB
    max_preview_bytes: int = 2 * MIB
    max_json_depth: int = 64
    max_json_nodes: int = 250_000
    max_lottie_layers: int = 1_000
    max_lottie_assets: int = 200
    max_lottie_images: int = 32
    max_lottie_seconds: int = 120
    max_lottie_frame_rate: int = 120
    max_dimension: int = 4_096
    max_gltf_json_bytes: int = 2 * MIB
    max_gltf_nodes: int = 1_024
    max_gltf_meshes: int = 256
    max_gltf_materials: int = 64
    max_gltf_textures: int = 32
    max_gltf_images: int = 16
    max_gltf_accessors: int = 8_192
    max_gltf_buffer_views: int = 8_192
    max_gltf_animations: int = 32
    max_gltf_skins: int = 16
    max_gltf_triangles: int = 500_000
    preview_max_side: int = 512


def content_type_matches(kind: RuntimeAssetKind, content_type: str) -> bool:
    if kind == "lottie":
        return content_type == LOTTIE_CONTENT_TYPE
    if kind == "gltf":
        return content_type == GLB_CONTENT_TYPE
    return content_type in IMAGE_CONTENT_TYPES
