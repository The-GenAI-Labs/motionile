import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final

from pydantic import JsonValue

from motionile.engine.provenance.types import AiDisclosure

IPTC_SOURCE_TYPES: Final = "http://cv.iptc.org/newscodes/digitalsourcetype/"
CLAIM_GENERATOR: Final = "Motionile"
ACTIONS_LABEL: Final = "c2pa.actions.v2"
CREATED_ACTION: Final = "c2pa.created"
PLACED_ACTION: Final = "c2pa.placed"
DISCLOSURE_LABEL: Final = "com.motionile.disclosure"
METADATA_NAMESPACE: Final = "com.motionile."
COMPONENT_RELATIONSHIP: Final = "componentOf"
MAX_INGREDIENTS: Final = 40
MAX_TITLE_CHARS: Final = 120
MAX_METADATA_VALUE_CHARS: Final = 500
LABEL_PATTERN: Final = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
VERSION_PATTERN: Final = re.compile(r"^[0-9A-Za-z][0-9A-Za-z.+-]{0,63}$")
SIGNABLE_MEDIA_TYPES: Final = frozenset({"video/mp4", "image/jpeg", "image/png", "image/webp", "audio/mp4"})


class DigitalSourceType(StrEnum):
    COMPOSITE_SYNTHETIC = IPTC_SOURCE_TYPES + "compositeSynthetic"
    TRAINED_ALGORITHMIC_MEDIA = IPTC_SOURCE_TYPES + "trainedAlgorithmicMedia"


class IngredientMetadataKey(StrEnum):
    ASSET_ID = "assetId"
    TRACK_ID = "trackId"
    SOURCE = "source"
    PROVIDER = "provider"
    MODEL = "model"
    STOCK_ID = "stockId"
    PAGE_URL = "pageUrl"
    LICENSE_NAME = "licenseName"
    LICENSE_URL = "licenseUrl"
    ATTRIBUTION = "attribution"
    AUTHOR_NAME = "authorName"
    AUTHOR_URL = "authorUrl"


@dataclass(frozen=True, slots=True)
class ManifestFacts:
    title: str
    media_type: str
    source_type: DigitalSourceType = DigitalSourceType.COMPOSITE_SYNTHETIC

    def __post_init__(self) -> None:
        if not 1 <= len(self.title) <= MAX_TITLE_CHARS:
            raise ValueError("a manifest title has 1 to 120 characters")
        if self.media_type not in SIGNABLE_MEDIA_TYPES:
            raise ValueError(f"{self.media_type} cannot carry content credentials here")


@dataclass(frozen=True, slots=True)
class Ingredient:
    label: str
    title: str
    media_type: str
    generated: bool
    metadata: Mapping[IngredientMetadataKey, str] = field(default_factory=dict[IngredientMetadataKey, str])

    def __post_init__(self) -> None:
        if LABEL_PATTERN.fullmatch(self.label) is None:
            raise ValueError("an ingredient label is a lowercase slug")
        if not 1 <= len(self.title) <= MAX_TITLE_CHARS:
            raise ValueError("an ingredient title has 1 to 120 characters")
        if self.media_type not in SIGNABLE_MEDIA_TYPES:
            raise ValueError(f"{self.media_type} is not a supported ingredient format")
        for key, value in self.metadata.items():
            IngredientMetadataKey(key)
            if not 1 <= len(value) <= MAX_METADATA_VALUE_CHARS:
                raise ValueError("an ingredient metadata value has 1 to 500 characters")


def namespaced(metadata: Mapping[IngredientMetadataKey, str]) -> dict[str, JsonValue]:
    return {METADATA_NAMESPACE + key.value: value for key, value in sorted(metadata.items())}


def ingredient_definition(ingredient: Ingredient) -> dict[str, JsonValue]:
    definition: dict[str, JsonValue] = {
        "title": ingredient.title,
        "format": ingredient.media_type,
        "relationship": COMPONENT_RELATIONSHIP,
        "label": ingredient.label,
    }
    if ingredient.metadata:
        definition["metadata"] = namespaced(ingredient.metadata)
    return definition


def software_agent(release_version: str) -> dict[str, JsonValue]:
    return {"name": CLAIM_GENERATOR, "version": release_version}


def placed_action(ingredient: Ingredient) -> dict[str, JsonValue]:
    action: dict[str, JsonValue] = {"action": PLACED_ACTION, "parameters": {"ingredientIds": [ingredient.label]}}
    if ingredient.generated:
        action["digitalSourceType"] = DigitalSourceType.TRAINED_ALGORITHMIC_MEDIA.value
    return action


def build_manifest(
    facts: ManifestFacts,
    ingredients: Sequence[Ingredient],
    disclosure: AiDisclosure | None,
    release_version: str,
) -> dict[str, JsonValue]:
    if VERSION_PATTERN.fullmatch(release_version) is None:
        raise ValueError("the release version is a short version string")
    if len(ingredients) > MAX_INGREDIENTS:
        raise ValueError(f"a manifest lists at most {MAX_INGREDIENTS} ingredients")
    labels = [ingredient.label for ingredient in ingredients]
    if len(set(labels)) != len(labels):
        raise ValueError("ingredient labels are unique")
    created: dict[str, JsonValue] = {
        "action": CREATED_ACTION,
        "digitalSourceType": facts.source_type.value,
        "softwareAgent": software_agent(release_version),
    }
    actions: list[JsonValue] = [created, *(placed_action(ingredient) for ingredient in ingredients)]
    assertions: list[JsonValue] = [
        {"label": ACTIONS_LABEL, "data": {"allActionsIncluded": True, "actions": actions}},
    ]
    if disclosure is not None:
        assertions.append({"label": DISCLOSURE_LABEL, "data": {"aiDisclosure": disclosure.value}})
    return {
        "claim_generator_info": [software_agent(release_version)],
        "title": facts.title,
        "format": facts.media_type,
        "assertions": assertions,
    }
