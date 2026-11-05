from uuid import UUID

import pytest

from motionile.core.storage.base import validate_key
from motionile.modules.media.domain import Aspect
from motionile.modules.media.keys import (
    brand_logo_key,
    brand_profile_prefix,
    legal_hold_key,
    legal_hold_prefix,
    private_scene_media_prefix,
    scene_media_frames_key,
    scene_media_original_key,
    scene_media_prefix,
    scene_media_variant_key,
    user_brand_prefix,
    user_media_prefix,
    user_private_prefix,
)

USER = UUID("0199eb00-0000-7000-8000-0000000000a1")
ASSET = UUID("0199eb00-0000-7000-8000-0000000000b2")
PROFILE = UUID("0199eb00-0000-7000-8000-0000000000c3")
REVIEW = UUID("0199eb00-0000-7000-8000-0000000000d4")
DIGEST = "0123456789abcdef" * 4


def test_scene_media_variants_are_served_from_the_user_media_prefix() -> None:
    key = scene_media_variant_key(USER, ASSET, Aspect.PORTRAIT)

    assert key == f"media/u/{USER}/scene-media/{ASSET}/9x16.webp"
    assert key.startswith(user_media_prefix(USER))
    assert key.startswith(scene_media_prefix(USER, ASSET))
    assert scene_media_variant_key(USER, ASSET, "16:9").endswith("/16x9.webp")


def test_originals_and_frame_sequences_stay_private() -> None:
    original = scene_media_original_key(USER, ASSET, "png")
    frames = scene_media_frames_key(USER, ASSET)

    assert original == f"private/u/{USER}/scene-media/{ASSET}/original.png"
    assert frames == f"private/u/{USER}/scene-media/{ASSET}/frames.webps"
    assert all(key.startswith(private_scene_media_prefix(USER, ASSET)) for key in (original, frames))
    assert all(key.startswith(user_private_prefix(USER)) for key in (original, frames))
    assert not any(key.startswith("media/") for key in (original, frames))


def test_brand_logos_live_under_the_profile_prefix() -> None:
    key = brand_logo_key(USER, PROFILE, "on-dark", "png")

    assert key == f"brand/u/{USER}/{PROFILE}/logo-on-dark.png"
    assert key.startswith(brand_profile_prefix(USER, PROFILE))
    assert brand_profile_prefix(USER, PROFILE).startswith(user_brand_prefix(USER))


def test_legal_hold_evidence_is_addressed_by_review_and_digest() -> None:
    key = legal_hold_key(REVIEW, DIGEST)

    assert key == f"legal-hold/{REVIEW}/{DIGEST}"
    assert key.startswith(legal_hold_prefix(REVIEW))


@pytest.mark.parametrize("variant", ["On-Dark", "../x", "", "a" * 33, "1st"])
def test_logo_variants_are_validated(variant: str) -> None:
    with pytest.raises(ValueError, match="logo variant"):
        brand_logo_key(USER, PROFILE, variant, "png")


@pytest.mark.parametrize("ext", ["PNG", "web p", "", "toolongext"])
def test_extensions_are_validated(ext: str) -> None:
    with pytest.raises(ValueError, match="extension"):
        scene_media_original_key(USER, ASSET, ext)


@pytest.mark.parametrize("digest", ["ABC", DIGEST.upper(), DIGEST[:-1], f"{DIGEST}/x"])
def test_legal_hold_digests_are_validated(digest: str) -> None:
    with pytest.raises(ValueError, match="content hash"):
        legal_hold_key(REVIEW, digest)


def test_every_new_key_is_a_valid_storage_key() -> None:
    keys = [
        scene_media_variant_key(USER, ASSET, Aspect.SQUARE),
        scene_media_original_key(USER, ASSET, "webp"),
        scene_media_frames_key(USER, ASSET),
        brand_logo_key(USER, PROFILE, "primary", "svg"),
        legal_hold_key(REVIEW, DIGEST),
    ]

    assert [validate_key(key) for key in keys] == keys
    assert len(set(keys)) == len(keys)
