from typing import Any
from uuid import UUID

import pytest
from pydantic import ValidationError
from tests.unit.engine.ai.support import clean_storyboard

from motionile.engine.ai.storyboard import Storyboard
from motionile.engine.ai.storyboard_v3 import (
    MAX_CLAIMS,
    MAX_MEDIA_REQUESTS_PER_SCENE,
    MEDIA_ROLES,
    STORYBOARD_V3_VERSION,
    ClaimSource,
    MediaRequest,
    MediaSelection,
    StoryboardV3,
)

BRAND = UUID("0199eb00-0000-7000-8000-0000000000b1")
ASSET = UUID("0199eb00-0000-7000-8000-0000000000a1")


def media_request(identifier: str = "skyline", **overrides: object) -> dict[str, Any]:
    return {
        "id": identifier,
        "role": "background",
        "description": "A calm city skyline at dawn in soft colors",
        "aspects": ["16:9"],
        "altText": "City skyline at dawn",
        **overrides,
    }


def document(**overrides: object) -> dict[str, Any]:
    base = clean_storyboard().model_dump(by_alias=True)
    scenes = [dict(item) for item in base["scenes"]]
    scenes[0]["mediaRequests"] = [media_request()]
    return {
        **base,
        "version": 3,
        "videoType": "promo-ad",
        "brandProfileId": str(BRAND),
        "claims": [
            {"id": "price", "text": "Plans start at 199 rupees", "source": "user_input", "sceneIds": ["hook"]},
        ],
        "scenes": scenes,
        **overrides,
    }


def test_a_version_three_document_parses_and_round_trips_in_camel_case() -> None:
    parsed = StoryboardV3.model_validate(document())

    assert parsed.version == STORYBOARD_V3_VERSION
    assert parsed.video_type == "promo-ad"
    assert parsed.brand_profile_id == BRAND
    assert parsed.claims[0].source is ClaimSource.USER_INPUT
    assert parsed.media_request_count == 1
    assert parsed.media_requests[0][0] == "hook"
    assert parsed.scenes[0].media_requests[0].selection == MediaSelection()
    assert StoryboardV3.model_validate_json(parsed.model_dump_json()) == parsed
    assert "mediaRequests" in parsed.model_dump_json()


def test_the_derived_totals_match_the_earlier_versions() -> None:
    earlier = clean_storyboard()
    parsed = StoryboardV3.model_validate(document())

    assert parsed.scene_total_ms == earlier.scene_total_ms
    assert parsed.planned_total_ms == earlier.planned_total_ms
    assert parsed.cited_chunk_ids == []


def test_version_three_requires_its_explicit_version() -> None:
    raw = document()
    del raw["version"]

    with pytest.raises(ValidationError):
        StoryboardV3.model_validate(raw)


def test_earlier_versions_are_not_read_as_version_three() -> None:
    with pytest.raises(ValidationError):
        StoryboardV3.model_validate(clean_storyboard().model_dump(by_alias=True))
    assert Storyboard.model_validate(clean_storyboard().model_dump(by_alias=True)).version == 1


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"claims": [{"id": "a", "text": "x", "source": "user_input", "sceneIds": ["missing"]}]}, "unknown scenes"),
        (
            {
                "claims": [
                    {"id": "a", "text": "x", "source": "user_input", "sceneIds": ["hook"]},
                    {"id": "a", "text": "y", "source": "user_input", "sceneIds": ["hook"]},
                ]
            },
            "claim IDs",
        ),
        ({"claims": [{"id": "a", "text": "x", "source": "web_source", "sceneIds": ["hook"]}]}, "reference"),
        ({"claims": [{"id": "a", "text": "x", "source": "rumor", "sceneIds": ["hook"]}]}, "source"),
        ({"claims": [{"id": "a", "text": "x", "source": "user_input", "sceneIds": ["hook", "hook"]}]}, "unique"),
        ({"videoType": "Promo Ad"}, "video_type|videoType"),
    ],
)
def test_invalid_claims_and_types_are_rejected(overrides: dict[str, object], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        StoryboardV3.model_validate(document(**overrides))


def test_too_many_claims_are_rejected() -> None:
    claims = [
        {"id": f"c{index}", "text": "x", "source": "user_input", "sceneIds": ["hook"]}
        for index in range(MAX_CLAIMS + 1)
    ]

    with pytest.raises(ValidationError):
        StoryboardV3.model_validate(document(claims=claims))


def scenes_with(requests: list[dict[str, Any]]) -> list[dict[str, Any]]:
    scenes = [dict(item) for item in document()["scenes"]]
    scenes[0]["mediaRequests"] = requests
    return scenes


@pytest.mark.parametrize(
    ("requests", "message"),
    [
        ([media_request(), media_request()], "unique within a scene"),
        ([media_request(f"r{index}") for index in range(MAX_MEDIA_REQUESTS_PER_SCENE + 1)], "at most"),
        ([media_request(aspects=["1:1"])], "aspect the storyboard does not render"),
        ([media_request(aspects=["16:9", "16:9"])], "aspects must be unique"),
        ([media_request(role="logo")], "role"),
        ([media_request(description="")], "description"),
        ([media_request(altText="x" * 201)], "alt"),
    ],
)
def test_invalid_media_requests_are_rejected(requests: list[dict[str, Any]], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        StoryboardV3.model_validate(document(scenes=scenes_with(requests)))


def test_every_documented_media_role_is_accepted() -> None:
    for role in MEDIA_ROLES:
        assert MediaRequest.model_validate(media_request(role=role)).role == role


@pytest.mark.parametrize(
    "selection",
    [
        {"kind": "stock", "provider": "pexels", "stockId": "2014422"},
        {"kind": "upload", "assetId": str(ASSET)},
        {"kind": "regenerate", "descriptionOverride": "A watercolor skyline"},
        {"kind": "none"},
        {},
    ],
)
def test_consistent_media_selections_are_accepted(selection: dict[str, object]) -> None:
    assert MediaSelection.model_validate(selection).kind in {"auto", "stock", "upload", "none", "regenerate"}


@pytest.mark.parametrize(
    "selection",
    [
        {"kind": "stock", "provider": "pexels"},
        {"kind": "auto", "provider": "pixabay", "stockId": "1"},
        {"kind": "upload"},
        {"kind": "stock", "provider": "pexels", "stockId": "1", "assetId": str(ASSET)},
        {"kind": "none", "descriptionOverride": "x"},
        {"kind": "stock", "provider": "shutterstock", "stockId": "1"},
        {"kind": "stock", "provider": "pexels", "stockId": "../etc/passwd"},
        {"kind": "auto", "extra": True},
    ],
)
def test_inconsistent_media_selections_are_rejected(selection: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        MediaSelection.model_validate(selection)
