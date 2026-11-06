import json
from pathlib import Path

import pytest
from pydantic import JsonValue
from tests.fakes.provenance import FailingKey, chain_key, self_signed_key, shared_chain, tiny_image, tiny_mp4

from motionile.engine.provenance import AiDisclosure
from motionile.engine.provenance.c2pa_sign import IngredientFile, ProvenanceError, sign_file, sign_file_sync
from motionile.engine.provenance.manifest import (
    DigitalSourceType,
    Ingredient,
    IngredientMetadataKey,
    ManifestFacts,
    build_manifest,
)
from motionile.engine.provenance.trust import TrustPolicy, c2pa_settings, certificate_serial
from motionile.engine.provenance.verify import (
    Expectation,
    TrustLevel,
    evaluate,
    moov_before_mdat,
    top_level_boxes,
    verify_file,
    verify_file_sync,
)
from motionile.modules.media.provenance_signing import development_chain

ASSISTED = AiDisclosure.AI_ASSISTED
COMPOSITE = DigitalSourceType.COMPOSITE_SYNTHETIC
UNTRUSTED = TrustPolicy()
VIDEO_EXPECTED = Expectation(COMPOSITE, 0, ASSISTED)


def anchored() -> TrustPolicy:
    return TrustPolicy(shared_chain().root_pem, require_trusted=True)


def video_manifest(ingredients: list[Ingredient] | None = None) -> dict[str, JsonValue]:
    return dict(
        build_manifest(ManifestFacts("Motionile video 16:9", "video/mp4"), ingredients or [], ASSISTED, "1.0.0")
    )


def write(path: Path, data: bytes) -> Path:
    path.write_bytes(data)
    return path


async def test_a_video_signs_and_verifies_as_trusted_against_its_root(tmp_path: Path) -> None:
    source = write(tmp_path / "video.mp4", tiny_mp4())

    signed = await sign_file(source, tmp_path / "signed.mp4", "video/mp4", video_manifest(), chain_key())

    result = await verify_file(signed.path, "video/mp4", anchored(), VIDEO_EXPECTED)
    assert result.ok
    assert result.trust is TrustLevel.TRUSTED
    assert result.certificate_serial == certificate_serial(shared_chain().chain_pem)
    assert signed.certificate_serial == result.certificate_serial
    assert len(signed.manifest_sha256) == 32
    assert moov_before_mdat(top_level_boxes(signed.path))


def test_without_anchors_the_video_is_valid_but_untrusted(tmp_path: Path) -> None:
    source = write(tmp_path / "video.mp4", tiny_mp4())
    signed = sign_file_sync(source, tmp_path / "signed.mp4", "video/mp4", video_manifest(), chain_key())

    result = verify_file_sync(signed.path, "video/mp4", UNTRUSTED, VIDEO_EXPECTED)

    assert result.ok
    assert result.trust is TrustLevel.UNTRUSTED
    assert result.state == "Valid"


def test_requiring_trust_rejects_an_unknown_issuer(tmp_path: Path) -> None:
    source = write(tmp_path / "video.mp4", tiny_mp4())
    signed = sign_file_sync(source, tmp_path / "signed.mp4", "video/mp4", video_manifest(), chain_key())
    other = TrustPolicy(development_chain().root_pem, require_trusted=True)

    result = verify_file_sync(signed.path, "video/mp4", other, VIDEO_EXPECTED)

    assert not result.ok
    assert "failure:signingCredential.untrusted" in result.problems


def test_a_changed_byte_makes_the_video_invalid(tmp_path: Path) -> None:
    source = write(tmp_path / "video.mp4", tiny_mp4())
    signed = sign_file_sync(source, tmp_path / "signed.mp4", "video/mp4", video_manifest(), chain_key())
    data = bytearray(signed.path.read_bytes())
    data[-5] ^= 0xFF
    signed.path.write_bytes(bytes(data))

    result = verify_file_sync(signed.path, "video/mp4", anchored(), VIDEO_EXPECTED)

    assert not result.ok
    assert result.trust is None
    assert "failure:assertion.bmffHash.mismatch" in result.problems


def test_a_file_without_a_manifest_is_reported(tmp_path: Path) -> None:
    source = write(tmp_path / "video.mp4", tiny_mp4())

    result = verify_file_sync(source, "video/mp4", UNTRUSTED, VIDEO_EXPECTED)

    assert result.problems == ("manifest_missing",)


def test_the_expected_source_type_and_disclosure_are_checked(tmp_path: Path) -> None:
    source = write(tmp_path / "video.mp4", tiny_mp4())
    signed = sign_file_sync(source, tmp_path / "signed.mp4", "video/mp4", video_manifest(), chain_key())
    wrong = Expectation(DigitalSourceType.TRAINED_ALGORITHMIC_MEDIA, 1, AiDisclosure.REALISTIC_SYNTHETIC)

    result = verify_file_sync(signed.path, "video/mp4", anchored(), wrong)

    assert set(result.problems) == {"source_type_mismatch", "ingredient_count_mismatch", "disclosure_mismatch"}


@pytest.mark.parametrize(
    ("image_format", "media_type"), [("PNG", "image/png"), ("JPEG", "image/jpeg"), ("WEBP", "image/webp")]
)
def test_posters_sign_with_a_data_hash(tmp_path: Path, image_format: str, media_type: str) -> None:
    source = write(tmp_path / "poster", tiny_image(image_format))
    manifest = build_manifest(ManifestFacts("Motionile poster 16:9", media_type), [], ASSISTED, "1.0.0")

    signed = sign_file_sync(source, tmp_path / "signed", media_type, manifest, chain_key())

    result = verify_file_sync(signed.path, media_type, anchored(), Expectation(COMPOSITE, 0, ASSISTED))
    assert result.ok


def test_ingredients_are_embedded_with_their_metadata(tmp_path: Path) -> None:
    source = write(tmp_path / "video.mp4", tiny_mp4())
    image = write(tmp_path / "scene.webp", tiny_image("WEBP"))
    ingredient = Ingredient(
        "scene-media-1",
        "Generated scene image",
        "image/webp",
        generated=True,
        metadata={IngredientMetadataKey.PROVIDER: "openai"},
    )

    signed = sign_file_sync(
        source,
        tmp_path / "signed.mp4",
        "video/mp4",
        video_manifest([ingredient]),
        chain_key(),
        ingredients=[IngredientFile(ingredient, image)],
    )

    result = verify_file_sync(signed.path, "video/mp4", anchored(), Expectation(COMPOSITE, 1, ASSISTED))
    assert result.ok
    assert b"com.motionile.provider" in signed.path.read_bytes()


def test_a_self_signed_certificate_cannot_sign(tmp_path: Path) -> None:
    source = write(tmp_path / "video.mp4", tiny_mp4())

    with pytest.raises(ProvenanceError):
        sign_file_sync(source, tmp_path / "signed.mp4", "video/mp4", video_manifest(), self_signed_key())

    assert not (tmp_path / "signed.mp4").exists()


def test_a_failing_key_surfaces_its_own_error(tmp_path: Path) -> None:
    source = write(tmp_path / "video.mp4", tiny_mp4())
    key = FailingKey(shared_chain().chain_pem, ConnectionError("kms unreachable"))

    with pytest.raises(ConnectionError, match="kms unreachable"):
        sign_file_sync(source, tmp_path / "signed.mp4", "video/mp4", video_manifest(), key)

    assert not (tmp_path / "signed.mp4").exists()


def test_a_manifest_for_another_format_is_refused(tmp_path: Path) -> None:
    source = write(tmp_path / "video.mp4", tiny_mp4())

    with pytest.raises(ProvenanceError, match="different format"):
        sign_file_sync(source, tmp_path / "signed.jpg", "image/jpeg", video_manifest(), chain_key())


def test_moov_after_mdat_is_a_problem(tmp_path: Path) -> None:
    source = write(tmp_path / "video.mp4", tiny_mp4(moov_first=False))
    signed = sign_file_sync(source, tmp_path / "signed.mp4", "video/mp4", video_manifest(), chain_key())

    result = verify_file_sync(signed.path, "video/mp4", anchored(), VIDEO_EXPECTED)

    assert "moov_after_mdat" in result.problems


def test_box_parsing_stops_on_a_broken_header(tmp_path: Path) -> None:
    broken = write(tmp_path / "broken.mp4", b"\x00\x00\x00\x04moov")

    assert top_level_boxes(broken) == []


def test_evaluation_requires_the_timestamp_when_asked() -> None:
    store = {
        "active_manifest": "m",
        "validation_state": "Trusted",
        "manifests": {
            "m": {
                "claim_generator_info": [{"name": "Motionile"}],
                "assertions": [
                    {
                        "label": "c2pa.actions.v2",
                        "data": {"actions": [{"action": "c2pa.created", "digitalSourceType": COMPOSITE.value}]},
                    }
                ],
                "signature_info": {"cert_serial_number": "7"},
            }
        },
        "validation_results": {
            "activeManifest": {
                "success": [
                    {"code": "claimSignature.validated"},
                    {"code": "claimSignature.insideValidity"},
                    {"code": "assertion.dataHash.match"},
                ]
            }
        },
    }
    policy = TrustPolicy(shared_chain().root_pem, require_trusted=True, require_timestamp=True)

    result = evaluate(json.dumps(store), "image/png", policy, Expectation(COMPOSITE))

    assert result.problems == ("missing:timeStamp.validated",)


def test_trust_policies_need_anchors_to_require_trust() -> None:
    with pytest.raises(ValueError, match="anchors"):
        TrustPolicy(require_trusted=True)


def test_settings_never_fetch_remote_manifests_or_ocsp() -> None:
    settings = c2pa_settings(anchored(), memory_threshold_mb=32)

    assert settings["verify"] == {"remote_manifest_fetch": False, "ocsp_fetch": False}
    assert settings["builder"] == {"thumbnail": {"enabled": False}}
    assert settings["core"] == {"backing_store_memory_threshold_in_mb": 32}
    assert settings["trust"] == {"user_anchors": shared_chain().root_pem.decode()}
