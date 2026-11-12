import json
from dataclasses import replace
from typing import Any

import pytest
from tests.unit.modules.runtime_assets.support import (
    data_uri,
    glb,
    jpeg_bytes,
    lottie_bytes,
    lottie_document,
    png_bytes,
    textured_glb,
    triangle_binary,
    triangle_document,
    triangle_glb,
)

from motionile.modules.runtime_assets.domain import RuntimeAssetLimits
from motionile.modules.runtime_assets.exceptions import RuntimeAssetRejectedError, RuntimeAssetTooLargeError
from motionile.modules.runtime_assets.validation import (
    GLTF_EXTENSION_ALLOWLIST,
    REJECTION_CODES,
    sniff_image_type,
    validate_asset,
)

LIMITS = RuntimeAssetLimits()


def rejection(kind: str, data: bytes, limits: RuntimeAssetLimits = LIMITS) -> str:
    with pytest.raises(RuntimeAssetRejectedError) as caught:
        validate_asset(kind, data, limits)  # type: ignore[arg-type]
    assert caught.value.code in REJECTION_CODES
    return caught.value.code


def shape_layer() -> dict[str, Any]:
    return lottie_document()["layers"][0]


def test_a_plain_lottie_is_accepted_with_its_facts() -> None:
    validated = validate_asset("lottie", lottie_bytes(), LIMITS)

    assert validated.content_type == "application/json"
    assert validated.facts == {
        "width": 200,
        "height": 200,
        "frameRate": 30,
        "durationMs": 2000,
        "version": "5.7.4",
        "layers": 1,
        "images": 0,
    }
    assert validated.images == ()


def test_lottie_expressions_are_rejected_anywhere() -> None:
    layer = shape_layer()
    layer["ks"]["r"] = {"a": 0, "k": 0, "x": "var $bm_rt = time * 360;"}

    assert rejection("lottie", lottie_bytes(layers=[layer])) == "lottie_expression"


def test_a_nested_expression_inside_a_precomposition_is_rejected() -> None:
    layer = shape_layer()
    layer["ks"]["o"]["x"] = "wiggle(1, 2)"
    precomp = {"id": "comp_0", "layers": [layer]}

    assert rejection("lottie", lottie_bytes(assets=[precomp])) == "lottie_expression"


def test_an_empty_expression_string_is_not_an_expression() -> None:
    layer = shape_layer()
    layer["ks"]["r"] = {"a": 0, "k": 0, "x": ""}

    assert validate_asset("lottie", lottie_bytes(layers=[layer]), LIMITS).facts["layers"] == 1


def test_text_randomizers_are_rejected() -> None:
    layer = shape_layer()
    layer["t"] = {"a": [{"s": {"rn": 1}}]}

    assert rejection("lottie", lottie_bytes(layers=[layer])) == "lottie_randomizer"


@pytest.mark.parametrize(
    "asset",
    [
        {"id": "image_0", "w": 8, "h": 8, "u": "images/", "p": "img_0.png", "e": 0},
        {"id": "image_0", "w": 8, "h": 8, "u": "", "p": "https://cdn.example/img.png", "e": 0},
        {"id": "image_0", "w": 8, "h": 8, "u": "", "p": "data:image/svg+xml;base64,PHN2Zz4=", "e": 1},
        {"id": "sound_0", "u": "", "p": "data:audio/mpeg;base64,AAAA", "e": 1},
    ],
)
def test_images_that_are_not_embedded_rasters_are_rejected(asset: dict[str, Any]) -> None:
    assert rejection("lottie", lottie_bytes(assets=[asset])) == "lottie_external_image"


def test_an_embedded_image_whose_bytes_lie_about_their_type_is_rejected() -> None:
    asset = {"id": "image_0", "w": 8, "h": 8, "u": "", "p": data_uri("image/png", jpeg_bytes()), "e": 1}

    assert rejection("lottie", lottie_bytes(assets=[asset])) == "lottie_external_image"


def test_embedded_images_are_returned_for_screening() -> None:
    image = png_bytes()
    asset = {"id": "image_0", "w": 8, "h": 8, "u": "", "p": data_uri("image/png", image), "e": 1}

    validated = validate_asset("lottie", lottie_bytes(assets=[asset]), LIMITS)

    assert [(item.media_type, item.data) for item in validated.images] == [("image/png", image)]


LAYER_CASES: list[tuple[dict[str, Any], str]] = [
    ({"layers": [{"ty": 5, "t": {"d": {"k": []}}}]}, "lottie_text_unsupported"),
    (
        {"fonts": {"list": [{"fName": "Roboto", "fPath": "https://fonts.example/roboto.css"}]}},
        "lottie_text_unsupported",
    ),
    ({"chars": [{"ch": "A"}]}, "lottie_text_unsupported"),
    ({"layers": [{"ty": 6}]}, "lottie_layer_unsupported"),
    ({"layers": [{"ty": 13}]}, "lottie_layer_unsupported"),
    ({"layers": [{"ty": "4"}]}, "lottie_layer_unsupported"),
]


@pytest.mark.parametrize(("overrides", "code"), LAYER_CASES)
def test_text_audio_and_unknown_layers_are_rejected(overrides: dict[str, Any], code: str) -> None:
    assert rejection("lottie", lottie_bytes(**overrides)) == code


@pytest.mark.parametrize(
    "data",
    [
        b"not json",
        b"[]",
        b'{"v": "5", "fr": NaN, "ip": 0, "op": 1, "w": 1, "h": 1, "layers": []}',
        json.dumps({"fr": 30, "ip": 0, "op": 30, "w": 10, "h": 10, "layers": []}).encode(),
        lottie_bytes(fr=0),
        lottie_bytes(op=0),
        lottie_bytes(w=0),
        lottie_bytes(w=5000),
        lottie_bytes(h=1.5),
        lottie_bytes(w=True),
        lottie_bytes(layers={"ty": 4}),
        "﻿{}".encode("utf-16"),
    ],
)
def test_malformed_lottie_files_are_invalid(data: bytes) -> None:
    assert rejection("lottie", data) == "lottie_invalid"


def test_too_long_or_too_deep_lottie_files_are_rejected() -> None:
    long_animation = lottie_bytes(fr=30, op=30 * 121)
    nested: Any = 0
    for _ in range(70):
        nested = [nested]

    assert rejection("lottie", long_animation) == "lottie_too_complex"
    assert rejection("lottie", lottie_bytes(meta=nested)) == "lottie_invalid"
    assert rejection("lottie", lottie_bytes(), replace(LIMITS, max_lottie_layers=0)) == "lottie_too_complex"


def test_deeply_nested_json_that_breaks_the_parser_is_invalid() -> None:
    assert rejection("lottie", b"[" * 200_000 + b"]" * 200_000) == "lottie_invalid"


def test_an_oversized_lottie_is_too_large() -> None:
    with pytest.raises(RuntimeAssetTooLargeError):
        validate_asset("lottie", lottie_bytes(), replace(LIMITS, max_lottie_bytes=10))


def test_a_simple_glb_is_accepted_with_its_counts() -> None:
    validated = validate_asset("gltf", triangle_glb(animations=[]), LIMITS)

    assert validated.content_type == "model/gltf-binary"
    assert validated.facts["triangles"] == 1
    assert validated.facts["meshes"] == 1
    assert validated.facts["animationNames"] == []


def test_embedded_textures_are_returned_for_screening() -> None:
    image = png_bytes()

    validated = validate_asset("gltf", textured_glb(image), LIMITS)

    assert [(item.media_type, item.data) for item in validated.images] == [("image/png", image)]


@pytest.mark.parametrize(
    "extra",
    [
        {"images": [{"uri": "texture.png"}]},
        {"images": [{"uri": "data:image/png;base64,AAAA"}]},
        {"buffers": [{"byteLength": 36, "uri": "model.bin"}]},
        {"extras": {"note": {"uri": "https://example.com/x"}}},
    ],
)
def test_any_uri_is_an_external_reference(extra: dict[str, Any]) -> None:
    assert rejection("gltf", triangle_glb(**extra)) == "gltf_external_uri"


EXTENSION_CASES: list[dict[str, Any]] = [
    {"extensionsUsed": ["KHR_draco_mesh_compression"]},
    {"extensionsRequired": ["EXT_meshopt_compression"]},
    {"extensionsUsed": ["KHR_texture_basisu"]},
    {"extensionsUsed": ["EXT_texture_webp"]},
    {"materials": [{"extensions": {"VENDOR_shader": {}}}]},
    {"materials": [{"extensions": ["KHR_materials_unlit"]}]},
]


@pytest.mark.parametrize("extra", EXTENSION_CASES)
def test_extensions_outside_the_allowlist_are_rejected(extra: dict[str, Any]) -> None:
    assert rejection("gltf", triangle_glb(**extra)) == "gltf_extension_unsupported"


def test_the_allowlist_never_needs_a_decoder_or_worker() -> None:
    assert (
        not {
            "KHR_draco_mesh_compression",
            "EXT_meshopt_compression",
            "KHR_texture_basisu",
            "EXT_texture_webp",
        }
        & GLTF_EXTENSION_ALLOWLIST
    )
    assert validate_asset("gltf", triangle_glb(extensionsUsed=["KHR_materials_unlit"]), LIMITS).facts["nodes"] == 1


def test_a_gltf_json_file_is_not_a_glb() -> None:
    document = json.dumps(triangle_document(36)).encode()

    assert rejection("gltf", document) == "gltf_not_glb"


@pytest.mark.parametrize(
    "data",
    [
        glb(triangle_document(36), triangle_binary(), extra_chunk=True),
        glb(triangle_document(36), None),
        glb({"asset": {"version": "1.0"}}, None),
        glb(triangle_document(36, bufferViews=[{"buffer": 0, "byteOffset": 32, "byteLength": 36}]), triangle_binary()),
        glb(triangle_document(36, bufferViews=[{"buffer": 1, "byteLength": 36}]), triangle_binary()),
        glb(triangle_document(999), triangle_binary()),
        glb(triangle_document(36, buffers=[{"byteLength": 36}, {"byteLength": 4}]), triangle_binary()),
        glb(triangle_document(36, meshes=[{"primitives": [{"attributes": {"POSITION": 9}}]}]), triangle_binary()),
        triangle_glb()[:-4],
    ],
)
def test_broken_glb_structures_are_invalid(data: bytes) -> None:
    assert rejection("gltf", data) in {"gltf_invalid", "gltf_not_glb"}


def test_a_texture_without_an_embedded_source_is_rejected() -> None:
    assert rejection("gltf", triangle_glb(textures=[{"sampler": 0}])) == "gltf_image_invalid"


def test_an_embedded_image_of_the_wrong_type_is_rejected() -> None:
    assert rejection("gltf", textured_glb(jpeg_bytes(), "image/png")) == "gltf_image_invalid"
    assert rejection("gltf", textured_glb(png_bytes(), "image/webp")) == "gltf_image_invalid"


def test_too_many_triangles_or_nodes_are_rejected() -> None:
    assert rejection("gltf", triangle_glb(), replace(LIMITS, max_gltf_triangles=0)) == "gltf_too_complex"
    assert rejection("gltf", triangle_glb(), replace(LIMITS, max_gltf_nodes=0)) == "gltf_too_complex"


def test_images_are_accepted_with_their_dimensions() -> None:
    texture = validate_asset("texture", png_bytes(8, 8), LIMITS)
    environment = validate_asset("environment", jpeg_bytes(16, 8), LIMITS)

    assert (texture.content_type, texture.facts) == ("image/png", {"width": 8, "height": 8})
    assert (environment.content_type, environment.facts) == ("image/jpeg", {"width": 16, "height": 8})


def test_environment_maps_must_be_equirectangular() -> None:
    assert rejection("environment", png_bytes(8, 8)) == "environment_not_equirect"


def test_images_are_bounded_and_must_decode() -> None:
    assert rejection("texture", b"GIF89a....") == "image_invalid"
    assert rejection("texture", png_bytes()[:30]) == "image_invalid"
    assert rejection("texture", png_bytes(8, 8), replace(LIMITS, max_dimension=4)) == "image_dimensions_too_large"
    assert rejection("texture", b"") == "image_invalid"


def test_sniffing_recognises_only_rasters() -> None:
    assert sniff_image_type(png_bytes()) == "image/png"
    assert sniff_image_type(jpeg_bytes()) == "image/jpeg"
    assert sniff_image_type(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "image/webp"
    assert sniff_image_type(b"<svg></svg>") is None
