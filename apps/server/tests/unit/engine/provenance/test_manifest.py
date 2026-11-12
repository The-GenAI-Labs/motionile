import json
from typing import cast

import pytest
from pydantic import JsonValue

from motionile.engine.provenance import AiDisclosure
from motionile.engine.provenance.manifest import (
    MAX_INGREDIENTS,
    DigitalSourceType,
    Ingredient,
    IngredientMetadataKey,
    ManifestFacts,
    build_manifest,
    ingredient_definition,
)

VIDEO = ManifestFacts("Motionile video 16:9", "video/mp4")


def scene_image(label: str = "scene-media-1", *, generated: bool = True) -> Ingredient:
    return Ingredient(
        label=label,
        title="Generated scene image",
        media_type="image/webp",
        generated=generated,
        metadata={IngredientMetadataKey.ASSET_ID: "0199eb00-0000-7000-8000-000000000001"},
    )


def test_the_manifest_starts_with_a_created_action_and_its_source_type() -> None:
    manifest = build_manifest(VIDEO, [], AiDisclosure.AI_ASSISTED, "1.4.0")

    assert manifest["claim_generator_info"] == [{"name": "Motionile", "version": "1.4.0"}]
    assert manifest["format"] == "video/mp4"
    assertions = manifest["assertions"]
    assert isinstance(assertions, list)
    actions = assertions[0]
    assert actions == {
        "label": "c2pa.actions.v2",
        "data": {
            "allActionsIncluded": True,
            "actions": [
                {
                    "action": "c2pa.created",
                    "digitalSourceType": "http://cv.iptc.org/newscodes/digitalsourcetype/compositeSynthetic",
                    "softwareAgent": {"name": "Motionile", "version": "1.4.0"},
                }
            ],
        },
    }
    assert assertions[1] == {"label": "com.motionile.disclosure", "data": {"aiDisclosure": "ai_assisted"}}


def test_each_ingredient_gets_a_placed_action_and_generated_ones_carry_their_source_type() -> None:
    stock = Ingredient("scene-media-2", "Licensed stock media", "image/jpeg", generated=False)
    manifest = build_manifest(VIDEO, [scene_image(), stock], AiDisclosure.REALISTIC_SYNTHETIC, "1.4.0")

    assertions = manifest["assertions"]
    assert isinstance(assertions, list)
    first = assertions[0]
    assert isinstance(first, dict)
    data = first["data"]
    assert isinstance(data, dict)
    actions = data["actions"]
    assert isinstance(actions, list)
    assert actions[1] == {
        "action": "c2pa.placed",
        "parameters": {"ingredientIds": ["scene-media-1"]},
        "digitalSourceType": DigitalSourceType.TRAINED_ALGORITHMIC_MEDIA.value,
    }
    assert actions[2] == {"action": "c2pa.placed", "parameters": {"ingredientIds": ["scene-media-2"]}}


def test_a_manifest_without_disclosure_has_only_the_actions() -> None:
    manifest = build_manifest(VIDEO, [], None, "0.0.0-dev")

    assertions = cast(list[dict[str, JsonValue]], manifest["assertions"])
    assert [item["label"] for item in assertions] == ["c2pa.actions.v2"]


def test_the_manifest_holds_no_prompt_text() -> None:
    manifest = build_manifest(VIDEO, [scene_image()], AiDisclosure.AI_ASSISTED, "1.0.0")

    encoded = json.dumps(manifest)
    assert "prompt" not in encoded.lower()


def test_ingredient_definitions_are_namespaced_components() -> None:
    definition = ingredient_definition(scene_image())

    assert definition == {
        "title": "Generated scene image",
        "format": "image/webp",
        "relationship": "componentOf",
        "label": "scene-media-1",
        "metadata": {"com.motionile.assetId": "0199eb00-0000-7000-8000-000000000001"},
    }


def test_an_ingredient_without_metadata_has_no_metadata_key() -> None:
    definition = ingredient_definition(Ingredient("music", "Licensed music track", "audio/mp4", generated=False))

    assert "metadata" not in definition


def test_duplicate_ingredient_labels_are_refused() -> None:
    with pytest.raises(ValueError, match="unique"):
        build_manifest(VIDEO, [scene_image(), scene_image()], None, "1.0.0")


def test_too_many_ingredients_are_refused() -> None:
    ingredients = [scene_image(f"scene-media-{index}") for index in range(MAX_INGREDIENTS + 1)]

    with pytest.raises(ValueError, match="at most"):
        build_manifest(VIDEO, ingredients, None, "1.0.0")


def test_the_release_version_is_checked() -> None:
    with pytest.raises(ValueError, match="version"):
        build_manifest(VIDEO, [], None, "1.0 beta <script>")


@pytest.mark.parametrize(
    ("label", "title", "media_type", "message"),
    [
        ("Scene", "Title", "image/webp", "slug"),
        ("scene", "", "image/webp", "title"),
        ("scene", "Title", "application/pdf", "format"),
    ],
)
def test_invalid_ingredients_are_refused(label: str, title: str, media_type: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        Ingredient(label, title, media_type, generated=False)


def test_unknown_metadata_keys_are_refused() -> None:
    with pytest.raises(ValueError, match="prompt"):
        Ingredient(
            "scene",
            "Title",
            "image/webp",
            generated=True,
            metadata=cast(dict[IngredientMetadataKey, str], {"prompt": "x"}),
        )


def test_metadata_values_are_bounded() -> None:
    with pytest.raises(ValueError, match="500"):
        Ingredient("scene", "Title", "image/webp", generated=True, metadata={IngredientMetadataKey.MODEL: "m" * 501})


def test_facts_refuse_unsigned_formats() -> None:
    with pytest.raises(ValueError, match="content credentials"):
        ManifestFacts("Motionile video", "video/webm")
