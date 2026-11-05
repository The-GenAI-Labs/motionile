from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from pydantic import ValidationError

from motionile.engine.media import (
    AssetProvenance,
    LikenessVerdict,
    MediaSource,
    SceneAssetRef,
    ScreenResult,
    StockCandidate,
)

ASSET = UUID("0199eb00-0000-7000-8000-0000000000a1")
VARIANT = UUID("0199eb00-0000-7000-8000-0000000000a2")
PROMPT_HASH = "ab" * 32
STOCK = {
    "source": "stock",
    "provider": "pexels",
    "stockId": "2014422",
    "pageUrl": "https://www.pexels.com/photo/2014422/",
    "licenseName": "Pexels License",
    "licenseUrl": "https://www.pexels.com/license/",
    "authorName": "Jane Doe",
    "authorUrl": "https://www.pexels.com/@jane",
}
CANDIDATE = {
    "provider": "pixabay",
    "stockId": "736885",
    "kind": "photo",
    "previewUrl": "https://cdn.pixabay.com/photo/preview.jpg",
    "pageUrl": "https://pixabay.com/photos/736885/",
    "authorName": "John",
    "authorUrl": "https://pixabay.com/users/john-1/",
    "width": 1920,
    "height": 1080,
    "licenseName": "Pixabay Content License",
    "licenseUrl": "https://pixabay.com/service/license-summary/",
}
SCREEN = {
    "containsText": False,
    "containsPerson": False,
    "containsFace": False,
    "containsLogoOrBrand": False,
    "containsMinor": False,
    "nsfw": False,
    "violence": False,
    "selfHarm": False,
    "confidence": 0.92,
}


def test_the_media_sources_match_the_asset_provenance_check() -> None:
    assert [source.value for source in MediaSource] == ["generated", "stock", "user_upload", "rendered"]


def test_stock_provenance_records_its_licence_and_round_trips() -> None:
    provenance = AssetProvenance.model_validate(STOCK)

    assert provenance.source is MediaSource.STOCK
    assert AssetProvenance.model_validate_json(provenance.model_dump_json()) == provenance


@pytest.mark.parametrize(
    "values",
    [
        {key: value for key, value in STOCK.items() if key != "licenseUrl"},
        {key: value for key, value in STOCK.items() if key != "stockId"},
        {"source": "generated", "provider": "openai", "model": "gpt-image-2.5-flare-2026-09-08"},
        {"source": "user_upload"},
        {"source": "generated", "provider": "openai", "model": "m", "promptSha256": PROMPT_HASH, "stockId": "1"},
        {**STOCK, "pageUrl": "http://www.pexels.com/photo/1/"},
        {**STOCK, "provider": "Pexels"},
        {"source": "rendered", "prompt": "never stored"},
    ],
)
def test_provenance_without_what_its_source_requires_is_rejected(values: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        AssetProvenance.model_validate(values)


def test_generated_and_uploaded_provenance_are_accepted() -> None:
    generated = AssetProvenance.model_validate(
        {
            "source": "generated",
            "provider": "openai",
            "model": "gpt-image-2.5-flare-2026-09-08",
            "promptSha256": PROMPT_HASH,
            "photographic": True,
            "screening": SCREEN,
        }
    )
    uploaded = AssetProvenance.model_validate(
        {"source": "user_upload", "rightsAttestedAt": datetime(2026, 11, 6, tzinfo=UTC).isoformat()}
    )

    assert generated.screening is not None
    assert generated.screening.findings == ()
    assert uploaded.rights_attested_at is not None


def test_screen_results_list_their_findings() -> None:
    result = ScreenResult.model_validate({**SCREEN, "containsText": True, "containsFace": True})

    assert result.findings == ("contains_text", "contains_face")
    with pytest.raises(ValidationError):
        ScreenResult.model_validate({**SCREEN, "confidence": 1.5})


@pytest.mark.parametrize(
    ("values", "valid"),
    [
        ({"allowed": True}, True),
        ({"allowed": False, "reasons": ["public_figure", "readable_text"]}, True),
        ({"allowed": False}, False),
        ({"allowed": True, "reasons": ["real_person"]}, False),
        ({"allowed": False, "reasons": ["real_person", "real_person"]}, False),
        ({"allowed": False, "reasons": ["celebrity"]}, False),
    ],
)
def test_likeness_verdicts_explain_refusals(values: dict[str, Any], valid: bool) -> None:
    if valid:
        assert LikenessVerdict.model_validate(values).allowed == values["allowed"]
    else:
        with pytest.raises(ValidationError):
            LikenessVerdict.model_validate(values)


def test_stock_candidates_give_videos_and_only_videos_a_duration() -> None:
    assert StockCandidate.model_validate(CANDIDATE).duration_ms is None
    assert StockCandidate.model_validate({**CANDIDATE, "kind": "video", "durationMs": 7000}).kind == "video"
    with pytest.raises(ValidationError):
        StockCandidate.model_validate({**CANDIDATE, "kind": "video"})
    with pytest.raises(ValidationError):
        StockCandidate.model_validate({**CANDIDATE, "durationMs": 7000})
    with pytest.raises(ValidationError):
        StockCandidate.model_validate({**CANDIDATE, "provider": "unsplash"})


def test_scene_asset_references_match_their_kind() -> None:
    image = SceneAssetRef.model_validate(
        {
            "assetId": str(ASSET),
            "kind": "image",
            "role": "illustration",
            "altText": "A gear",
            "variants": {"16:9": str(VARIANT)},
        }
    )
    sequence = SceneAssetRef.model_validate(
        {
            "assetId": str(ASSET),
            "kind": "sequence",
            "role": "b-roll",
            "altText": "Waves",
            "fps": 30,
            "frameCount": 240,
            "durationMs": 8000,
        }
    )

    assert image.variants == {"16:9": VARIANT}
    assert sequence.frame_count == 240


@pytest.mark.parametrize(
    "values",
    [
        {"kind": "image", "variants": {}},
        {"kind": "image", "variants": {"16:9": str(VARIANT)}, "fps": 30},
        {"kind": "sequence", "fps": 30, "frameCount": 240},
        {"kind": "sequence", "fps": 120, "frameCount": 240, "durationMs": 2000},
        {"kind": "image", "variants": {"4:3": str(VARIANT)}},
    ],
)
def test_inconsistent_scene_asset_references_are_rejected(values: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        SceneAssetRef.model_validate({"assetId": str(ASSET), "role": "photo", "altText": "x", **values})
