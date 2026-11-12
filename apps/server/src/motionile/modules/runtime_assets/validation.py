import base64
import binascii
import json
import re
import struct
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, NoReturn, TypeIs, cast

from motionile.engine.media.variants import UnsupportedImageError, inspect_image
from motionile.modules.runtime_assets.domain import (
    JPEG_CONTENT_TYPE,
    PNG_CONTENT_TYPE,
    WEBP_CONTENT_TYPE,
    RuntimeAssetKind,
    RuntimeAssetLimits,
)
from motionile.modules.runtime_assets.exceptions import RuntimeAssetRejectedError, RuntimeAssetTooLargeError

PNG_MAGIC: Final = b"\x89PNG\r\n\x1a\n"
JPEG_MAGIC: Final = b"\xff\xd8\xff"
RIFF_MAGIC: Final = b"RIFF"
WEBP_MAGIC: Final = b"WEBP"
GLB_MAGIC: Final = b"glTF"
GLB_VERSION: Final = 2
GLB_HEADER: Final = struct.Struct("<4sII")
GLB_CHUNK_HEADER: Final = struct.Struct("<II")
GLB_JSON_CHUNK: Final = 0x4E4F534A
GLB_BIN_CHUNK: Final = 0x004E4942
GLTF_VERSION: Final = "2.0"
TRIANGLES_MODE: Final = 4
GLTF_IMAGE_TYPES: Final = frozenset({PNG_CONTENT_TYPE, JPEG_CONTENT_TYPE})
GLTF_EXTENSION_ALLOWLIST: Final = frozenset(
    {
        "KHR_lights_punctual",
        "KHR_materials_anisotropy",
        "KHR_materials_clearcoat",
        "KHR_materials_dispersion",
        "KHR_materials_emissive_strength",
        "KHR_materials_ior",
        "KHR_materials_iridescence",
        "KHR_materials_sheen",
        "KHR_materials_specular",
        "KHR_materials_transmission",
        "KHR_materials_unlit",
        "KHR_materials_volume",
        "KHR_mesh_quantization",
        "KHR_texture_transform",
    }
)
GLTF_COUNTED: Final = (
    ("nodes", "max_gltf_nodes"),
    ("meshes", "max_gltf_meshes"),
    ("materials", "max_gltf_materials"),
    ("textures", "max_gltf_textures"),
    ("images", "max_gltf_images"),
    ("accessors", "max_gltf_accessors"),
    ("bufferViews", "max_gltf_buffer_views"),
    ("animations", "max_gltf_animations"),
    ("skins", "max_gltf_skins"),
)
LOTTIE_LAYER_TYPES: Final = frozenset({0, 1, 2, 3, 4})
LOTTIE_TEXT_LAYER: Final = 5
LOTTIE_IMAGE_URI: Final = re.compile(r"^data:(image/(?:png|jpeg|webp));base64,([A-Za-z0-9+/=\s]+)$")
ENVIRONMENT_RATIO: Final = 2

LOTTIE_INVALID: Final = "lottie_invalid"
LOTTIE_EXPRESSION: Final = "lottie_expression"
LOTTIE_RANDOMIZER: Final = "lottie_randomizer"
LOTTIE_EXTERNAL_IMAGE: Final = "lottie_external_image"
LOTTIE_TEXT_UNSUPPORTED: Final = "lottie_text_unsupported"
LOTTIE_LAYER_UNSUPPORTED: Final = "lottie_layer_unsupported"
LOTTIE_TOO_COMPLEX: Final = "lottie_too_complex"
GLTF_NOT_GLB: Final = "gltf_not_glb"
GLTF_INVALID: Final = "gltf_invalid"
GLTF_EXTERNAL_URI: Final = "gltf_external_uri"
GLTF_EXTENSION_UNSUPPORTED: Final = "gltf_extension_unsupported"
GLTF_TOO_COMPLEX: Final = "gltf_too_complex"
GLTF_IMAGE_INVALID: Final = "gltf_image_invalid"
IMAGE_INVALID: Final = "image_invalid"
IMAGE_TOO_LARGE: Final = "image_dimensions_too_large"
ENVIRONMENT_NOT_EQUIRECT: Final = "environment_not_equirect"
PREVIEW_INVALID: Final = "preview_invalid"
REJECTION_CODES: Final = frozenset(
    {
        LOTTIE_INVALID,
        LOTTIE_EXPRESSION,
        LOTTIE_RANDOMIZER,
        LOTTIE_EXTERNAL_IMAGE,
        LOTTIE_TEXT_UNSUPPORTED,
        LOTTIE_LAYER_UNSUPPORTED,
        LOTTIE_TOO_COMPLEX,
        GLTF_NOT_GLB,
        GLTF_INVALID,
        GLTF_EXTERNAL_URI,
        GLTF_EXTENSION_UNSUPPORTED,
        GLTF_TOO_COMPLEX,
        GLTF_IMAGE_INVALID,
        IMAGE_INVALID,
        IMAGE_TOO_LARGE,
        ENVIRONMENT_NOT_EQUIRECT,
        PREVIEW_INVALID,
    }
)


@dataclass(frozen=True, slots=True)
class EmbeddedImage:
    media_type: str
    data: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class ValidatedAsset:
    content_type: str
    facts: Mapping[str, Any]
    images: tuple[EmbeddedImage, ...] = ()


def reject(code: str, detail: str) -> NoReturn:
    raise RuntimeAssetRejectedError(detail, code=code)


def sniff_image_type(data: bytes) -> str | None:
    if data.startswith(PNG_MAGIC):
        return PNG_CONTENT_TYPE
    if data.startswith(JPEG_MAGIC):
        return JPEG_CONTENT_TYPE
    if data[:4] == RIFF_MAGIC and data[8:12] == WEBP_MAGIC:
        return WEBP_CONTENT_TYPE
    return None


type JsonObject = dict[str, object]
type JsonArray = list[object]


def forbid_constant(value: str) -> NoReturn:
    raise ValueError(f"non-finite number {value}")


def as_object(value: object) -> JsonObject | None:
    return cast("JsonObject", value) if isinstance(value, dict) else None


def as_array(value: object) -> JsonArray | None:
    return cast("JsonArray", value) if isinstance(value, list) else None


def children(value: object) -> list[object]:
    found = as_object(value)
    if found is not None:
        return list(found.values())
    return list(as_array(value) or [])


def parse_json(data: bytes, limits: RuntimeAssetLimits, code: str) -> object:
    try:
        parsed: object = json.loads(data.decode("utf-8"), parse_constant=forbid_constant)
    except (ValueError, RecursionError):
        reject(code, "The file is not valid JSON.")
    check_json_shape(parsed, limits, code)
    return parsed


def check_json_shape(value: object, limits: RuntimeAssetLimits, code: str) -> None:
    stack: list[tuple[object, int]] = [(value, 1)]
    nodes = 0
    while stack:
        current, depth = stack.pop()
        nodes += 1
        if depth > limits.max_json_depth or nodes > limits.max_json_nodes:
            reject(code, "The JSON is nested too deeply or has too many values.")
        stack.extend((child, depth + 1) for child in children(current))


def walk_objects(value: object) -> Iterator[JsonObject]:
    stack: list[object] = [value]
    while stack:
        current = stack.pop()
        found = as_object(current)
        if found is not None:
            yield found
        stack.extend(children(current))


def is_number(value: object) -> TypeIs[int | float]:
    return isinstance(value, int | float) and not isinstance(value, bool)


def is_whole(value: object) -> TypeIs[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def require_object(value: object, code: str, detail: str) -> JsonObject:
    found = as_object(value)
    if found is None:
        reject(code, detail)
    return found


def require_array(value: object, code: str, detail: str) -> JsonArray:
    found = as_array(value)
    if found is None:
        reject(code, detail)
    return found


def validate_lottie(data: bytes, limits: RuntimeAssetLimits) -> ValidatedAsset:
    if len(data) > limits.max_lottie_bytes:
        raise RuntimeAssetTooLargeError
    document = require_object(parse_json(data, limits, LOTTIE_INVALID), LOTTIE_INVALID, "A Lottie file is an object.")
    facts = lottie_facts(document, limits)
    for item in walk_objects(document):
        lottie_object_problems(item)
    layers = lottie_layers(document, limits)
    for layer in layers:
        check_lottie_layer(layer)
    if lottie_has_text(document):
        reject(LOTTIE_TEXT_UNSUPPORTED, "Text layers, fonts and glyphs are not supported.")
    images = lottie_images(document, limits)
    return ValidatedAsset("application/json", {**facts, "layers": len(layers), "images": len(images)}, images)


def lottie_facts(document: JsonObject, limits: RuntimeAssetLimits) -> dict[str, object]:
    version, frame_rate, start, end = document.get("v"), document.get("fr"), document.get("ip"), document.get("op")
    width, height = document.get("w"), document.get("h")
    if not isinstance(version, str) or as_array(document.get("layers")) is None:
        reject(LOTTIE_INVALID, "A Lottie file needs a version and a list of layers.")
    if not (is_number(frame_rate) and is_number(start) and is_number(end)):
        reject(LOTTIE_INVALID, "A Lottie file needs a frame rate, an in point and an out point.")
    if not (0 < frame_rate <= limits.max_lottie_frame_rate) or end <= start:
        reject(LOTTIE_INVALID, "The frame rate or the in and out points are out of range.")
    if (end - start) / frame_rate > limits.max_lottie_seconds:
        reject(LOTTIE_TOO_COMPLEX, f"An animation may last at most {limits.max_lottie_seconds} seconds.")
    if not (is_whole(width) and is_whole(height)):
        reject(LOTTIE_INVALID, "The width and height must be whole numbers.")
    if not (0 < width <= limits.max_dimension and 0 < height <= limits.max_dimension):
        reject(LOTTIE_INVALID, "The width or height is out of range.")
    return {
        "width": width,
        "height": height,
        "frameRate": frame_rate,
        "durationMs": round((end - start) * 1000 / frame_rate),
        "version": version[:16],
    }


def lottie_object_problems(item: JsonObject) -> None:
    expression = item.get("x")
    if isinstance(expression, str) and expression.strip():
        reject(LOTTIE_EXPRESSION, "Expressions are not allowed.")
    randomizer = item.get("rn")
    if randomizer is True or (is_number(randomizer) and randomizer != 0):
        reject(LOTTIE_RANDOMIZER, "Text randomizers are not allowed.")


def lottie_assets(document: JsonObject) -> JsonArray:
    return require_array(document.get("assets", []), LOTTIE_INVALID, "The assets must be a list.")


def lottie_layers(document: JsonObject, limits: RuntimeAssetLimits) -> list[JsonObject]:
    assets = lottie_assets(document)
    if len(assets) > limits.max_lottie_assets:
        reject(LOTTIE_TOO_COMPLEX, "The animation has too many assets.")
    groups: list[object] = [document.get("layers")]
    for asset in assets:
        found = as_object(asset)
        if found is not None and "layers" in found:
            groups.append(found["layers"])
    layers: list[JsonObject] = []
    for group in groups:
        for layer in require_array(group, LOTTIE_INVALID, "Layers must be a list."):
            layers.append(require_object(layer, LOTTIE_INVALID, "Each layer must be an object."))
            if len(layers) > limits.max_lottie_layers:
                reject(LOTTIE_TOO_COMPLEX, "The animation has too many layers.")
    return layers


def check_lottie_layer(layer: JsonObject) -> None:
    layer_type = layer.get("ty")
    if layer_type == LOTTIE_TEXT_LAYER:
        reject(LOTTIE_TEXT_UNSUPPORTED, "Text layers are not supported.")
    if not is_whole(layer_type) or layer_type not in LOTTIE_LAYER_TYPES:
        reject(LOTTIE_LAYER_UNSUPPORTED, "Only precomposition, solid, image, null and shape layers are supported.")


def lottie_has_text(document: JsonObject) -> bool:
    fonts = document.get("fonts")
    font_object = as_object(fonts)
    font_list = font_object.get("list") if font_object is not None else fonts
    return bool(font_list) or bool(document.get("chars"))


def lottie_images(document: JsonObject, limits: RuntimeAssetLimits) -> tuple[EmbeddedImage, ...]:
    images: list[EmbeddedImage] = []
    for asset in lottie_assets(document):
        found = require_object(asset, LOTTIE_INVALID, "Each asset must be an object.")
        if "layers" in found:
            continue
        if "p" not in found:
            reject(LOTTIE_INVALID, "An asset must be a precomposition or an embedded image.")
        images.append(embedded_lottie_image(found, limits))
        if len(images) > limits.max_lottie_images:
            reject(LOTTIE_TOO_COMPLEX, "The animation embeds too many images.")
    return tuple(images)


def embedded_lottie_image(asset: JsonObject, limits: RuntimeAssetLimits) -> EmbeddedImage:
    path, directory = asset.get("p"), asset.get("u", "")
    found = LOTTIE_IMAGE_URI.fullmatch(path) if isinstance(path, str) else None
    if found is None or directory not in ("", None):
        reject(LOTTIE_EXTERNAL_IMAGE, "Images must be embedded as PNG, JPEG or WebP data URIs.")
    try:
        data = base64.b64decode(re.sub(r"\s", "", found.group(2)), validate=True)
    except (binascii.Error, ValueError):
        reject(LOTTIE_EXTERNAL_IMAGE, "An embedded image is not valid base64.")
    if len(data) > limits.max_image_bytes or sniff_image_type(data) != found.group(1):
        reject(LOTTIE_EXTERNAL_IMAGE, "An embedded image is too large or not the type it declares.")
    return EmbeddedImage(found.group(1), data)


@dataclass(frozen=True, slots=True)
class GlbChunks:
    document: bytes
    binary: bytes


def glb_chunks(data: bytes) -> GlbChunks:
    if len(data) < GLB_HEADER.size or data[:4] != GLB_MAGIC:
        reject(GLTF_NOT_GLB, "Only binary glTF (GLB) files are accepted.")
    _, version, length = GLB_HEADER.unpack_from(data)
    if version != GLB_VERSION or length != len(data):
        reject(GLTF_INVALID, "The GLB header is not version 2 or its length is wrong.")
    chunks: list[tuple[int, bytes]] = []
    offset = GLB_HEADER.size
    while offset < length:
        if offset + GLB_CHUNK_HEADER.size > length:
            reject(GLTF_INVALID, "A GLB chunk header is truncated.")
        chunk_length, chunk_type = GLB_CHUNK_HEADER.unpack_from(data, offset)
        offset += GLB_CHUNK_HEADER.size
        if chunk_length % 4 or offset + chunk_length > length:
            reject(GLTF_INVALID, "A GLB chunk is misaligned or truncated.")
        chunks.append((chunk_type, data[offset : offset + chunk_length]))
        offset += chunk_length
    kinds = [chunk_type for chunk_type, _ in chunks]
    if kinds not in ([GLB_JSON_CHUNK], [GLB_JSON_CHUNK, GLB_BIN_CHUNK]):
        reject(GLTF_INVALID, "A GLB must hold one JSON chunk and at most one binary chunk.")
    return GlbChunks(chunks[0][1], chunks[1][1] if len(chunks) > 1 else b"")


def validate_glb(data: bytes, limits: RuntimeAssetLimits) -> ValidatedAsset:
    if len(data) > limits.max_asset_bytes:
        raise RuntimeAssetTooLargeError
    chunks = glb_chunks(data)
    if len(chunks.document) > limits.max_gltf_json_bytes:
        reject(GLTF_TOO_COMPLEX, "The glTF JSON is too large.")
    document = require_object(parse_json(chunks.document, limits, GLTF_INVALID), GLTF_INVALID, "glTF is an object.")
    asset = as_object(document.get("asset"))
    if asset is None or asset.get("version") != GLTF_VERSION:
        reject(GLTF_INVALID, "The glTF asset version must be 2.0.")
    check_gltf_references(document)
    counts = gltf_counts(document, limits)
    views = gltf_buffer_views(document, chunks.binary)
    triangles = gltf_triangles(document)
    if triangles > limits.max_gltf_triangles:
        reject(GLTF_TOO_COMPLEX, f"A model may have at most {limits.max_gltf_triangles} triangles.")
    images = gltf_images(document, views, chunks.binary)
    check_gltf_textures(document, len(images))
    facts = {**counts, "triangles": triangles, "animationNames": gltf_animation_names(document)}
    return ValidatedAsset("model/gltf-binary", facts, images)


def gltf_list(document: JsonObject, name: str) -> JsonArray:
    return require_array(document.get(name, []), GLTF_INVALID, f"glTF {name} must be a list.")


def check_gltf_references(document: JsonObject) -> None:
    declared = [*gltf_list(document, "extensionsUsed"), *gltf_list(document, "extensionsRequired")]
    if any(not isinstance(name, str) or name not in GLTF_EXTENSION_ALLOWLIST for name in declared):
        reject(GLTF_EXTENSION_UNSUPPORTED, "The model uses a glTF extension that is not allowed.")
    for item in walk_objects(document):
        if "uri" in item:
            reject(GLTF_EXTERNAL_URI, "Buffers and images must be embedded; no uri is allowed.")
        if "extensions" not in item:
            continue
        extensions = as_object(item["extensions"])
        if extensions is None or any(name not in GLTF_EXTENSION_ALLOWLIST for name in extensions):
            reject(GLTF_EXTENSION_UNSUPPORTED, "The model uses a glTF extension that is not allowed.")


def gltf_counts(document: JsonObject, limits: RuntimeAssetLimits) -> dict[str, int]:
    counts: dict[str, int] = {}
    for name, limit_name in GLTF_COUNTED:
        items = gltf_list(document, name)
        if len(items) > getattr(limits, limit_name):
            reject(GLTF_TOO_COMPLEX, f"The model has too many {name}.")
        counts[name] = len(items)
    return counts


@dataclass(frozen=True, slots=True)
class BufferView:
    start: int
    size: int


def gltf_buffer_views(document: JsonObject, binary: bytes) -> list[BufferView]:
    buffers = gltf_list(document, "buffers")
    if len(buffers) > 1:
        reject(GLTF_INVALID, "A GLB may have only its embedded binary buffer.")
    if buffers:
        length = require_object(buffers[0], GLTF_INVALID, "A buffer is an object.").get("byteLength")
        if not is_whole(length) or not 0 < length <= len(binary):
            reject(GLTF_INVALID, "The buffer length does not fit the binary chunk.")
    views: list[BufferView] = []
    for view in gltf_list(document, "bufferViews"):
        entry = require_object(view, GLTF_INVALID, "A buffer view is an object.")
        start, size = entry.get("byteOffset", 0), entry.get("byteLength")
        if entry.get("buffer") != 0 or not buffers:
            reject(GLTF_INVALID, "Every buffer view must use the embedded buffer.")
        if not (is_whole(start) and is_whole(size)):
            reject(GLTF_INVALID, "A buffer view needs a whole-number offset and length.")
        if start < 0 or size <= 0 or start + size > len(binary):
            reject(GLTF_INVALID, "A buffer view lies outside the binary chunk.")
        views.append(BufferView(start, size))
    return views


def accessor_count(accessors: Sequence[object], index: object) -> int:
    if not is_whole(index) or not 0 <= index < len(accessors):
        reject(GLTF_INVALID, "A primitive refers to a missing accessor.")
    count = require_object(accessors[index], GLTF_INVALID, "An accessor is an object.").get("count")
    if not is_whole(count) or count < 0:
        reject(GLTF_INVALID, "An accessor needs a whole-number count.")
    return count


def gltf_triangles(document: JsonObject) -> int:
    accessors = gltf_list(document, "accessors")
    total = 0
    for mesh in gltf_list(document, "meshes"):
        primitives = require_object(mesh, GLTF_INVALID, "A mesh is an object.").get("primitives", [])
        for primitive in require_array(primitives, GLTF_INVALID, "Mesh primitives must be a list."):
            entry = require_object(primitive, GLTF_INVALID, "A primitive is an object.")
            if entry.get("mode", TRIANGLES_MODE) != TRIANGLES_MODE:
                continue
            attributes = require_object(entry.get("attributes"), GLTF_INVALID, "A primitive needs attributes.")
            source = entry["indices"] if "indices" in entry else attributes.get("POSITION")
            total += accessor_count(accessors, source) // 3
    return total


def gltf_images(document: JsonObject, views: Sequence[BufferView], binary: bytes) -> tuple[EmbeddedImage, ...]:
    images: list[EmbeddedImage] = []
    for image in gltf_list(document, "images"):
        entry = require_object(image, GLTF_IMAGE_INVALID, "An image is an object.")
        index, media_type = entry.get("bufferView"), entry.get("mimeType")
        if not is_whole(index) or not 0 <= index < len(views):
            reject(GLTF_EXTERNAL_URI, "Every image must be embedded through a buffer view.")
        if not isinstance(media_type, str) or media_type not in GLTF_IMAGE_TYPES:
            reject(GLTF_IMAGE_INVALID, "Embedded images must be PNG or JPEG.")
        view = views[index]
        data = binary[view.start : view.start + view.size]
        if sniff_image_type(data) != media_type:
            reject(GLTF_IMAGE_INVALID, "An embedded image is not the type it declares.")
        images.append(EmbeddedImage(media_type, data))
    return tuple(images)


def check_gltf_textures(document: JsonObject, image_count: int) -> None:
    for texture in gltf_list(document, "textures"):
        source = require_object(texture, GLTF_INVALID, "A texture is an object.").get("source")
        if not is_whole(source) or not 0 <= source < image_count:
            reject(GLTF_IMAGE_INVALID, "Every texture must use an embedded image as its source.")


def gltf_animation_names(document: JsonObject) -> list[str]:
    names: list[str] = []
    for index, animation in enumerate(gltf_list(document, "animations")):
        found = as_object(animation)
        name = found.get("name") if found is not None else None
        names.append(name[:64] if isinstance(name, str) and name else f"animation-{index}")
    return names


def validate_image(data: bytes, kind: RuntimeAssetKind, limits: RuntimeAssetLimits) -> ValidatedAsset:
    if len(data) > limits.max_image_bytes:
        raise RuntimeAssetTooLargeError
    sniffed = sniff_image_type(data)
    if sniffed is None:
        reject(IMAGE_INVALID, "Textures and environment maps must be PNG, JPEG or WebP images.")
    try:
        facts = inspect_image(data)
    except UnsupportedImageError:
        reject(IMAGE_INVALID, "The image could not be read.")
    if facts.media_type != sniffed:
        reject(IMAGE_INVALID, "The image is not the type its bytes declare.")
    if facts.width > limits.max_dimension or facts.height > limits.max_dimension:
        reject(IMAGE_TOO_LARGE, f"Images may be at most {limits.max_dimension} pixels on each side.")
    if kind == "environment" and facts.width != facts.height * ENVIRONMENT_RATIO:
        reject(ENVIRONMENT_NOT_EQUIRECT, "Environment maps must be equirectangular, twice as wide as tall.")
    return ValidatedAsset(sniffed, {"width": facts.width, "height": facts.height})


def validate_asset(kind: RuntimeAssetKind, data: bytes, limits: RuntimeAssetLimits) -> ValidatedAsset:
    if not data:
        reject(IMAGE_INVALID if kind in ("texture", "environment") else f"{kind}_invalid", "The file is empty.")
    if kind == "lottie":
        return validate_lottie(data, limits)
    if kind == "gltf":
        return validate_glb(data, limits)
    return validate_image(data, kind, limits)
