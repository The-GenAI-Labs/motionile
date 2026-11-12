from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from motionile.engine.ai.formats import FormatSpec, ProductFields
from motionile.engine.ai.skills.loader import shipped_format_specs
from motionile.engine.ai.storyboard_v3 import StoryboardV3

ASPECT = "9:16"


@dataclass(frozen=True)
class SceneDraft:
    id: str
    narration: str
    on_screen: Sequence[str] = ()
    duration_ms: int = 5_000
    media: Sequence[Mapping[str, object]] = ()


@dataclass(frozen=True)
class ClaimDraft:
    id: str
    text: str
    scene_ids: Sequence[str]
    source: str = "user_input"
    source_ref: str | None = None


@dataclass(frozen=True)
class BoardDraft:
    scenes: Sequence[SceneDraft]
    video_type: str = "promo-ad"
    claims: Sequence[ClaimDraft] = field(default_factory=tuple[ClaimDraft, ...])
    aspects: Sequence[str] = (ASPECT,)
    duration_ms: int | None = None


def spec(slug: str) -> FormatSpec:
    return shipped_format_specs()[slug]


def scene_document(draft: SceneDraft, position: int, aspects: Sequence[str]) -> dict[str, object]:
    return {
        "id": draft.id,
        "position": position,
        "goal": f"Scene {draft.id}",
        "narration": draft.narration,
        "visualBrief": "Shapes move.",
        "layoutNotes": dict.fromkeys(aspects, "Centred."),
        "onScreenText": list(draft.on_screen),
        "targetDurationMs": draft.duration_ms,
        "mediaRequests": list(draft.media),
    }


def claim_document(draft: ClaimDraft) -> dict[str, object]:
    document: dict[str, object] = {
        "id": draft.id,
        "text": draft.text,
        "source": draft.source,
        "sceneIds": list(draft.scene_ids),
    }
    if draft.source_ref is not None:
        document["sourceRef"] = draft.source_ref
    return document


def board_document(draft: BoardDraft) -> dict[str, object]:
    total = draft.duration_ms or sum(scene.duration_ms for scene in draft.scenes)
    return {
        "version": 3,
        "title": "A video",
        "summary": "A short video.",
        "audienceLevel": "beginner",
        "language": "en",
        "targetDurationMs": total,
        "aspects": list(draft.aspects),
        "styleSkill": "minimal-dark",
        "videoType": draft.video_type,
        "claims": [claim_document(claim) for claim in draft.claims],
        "scenes": [scene_document(scene, index, draft.aspects) for index, scene in enumerate(draft.scenes)],
    }


def board(draft: BoardDraft) -> StoryboardV3:
    return StoryboardV3.model_validate(board_document(draft))


def product(cta: str = "Shop the kit", **changes: object) -> ProductFields:
    values: dict[str, object] = {
        "kind": "product",
        "productName": "Brewly Cold Brew Kit",
        "keyFeatures": ["Brews overnight in the fridge", "Reusable steel filter"],
        "offer": "20% off your first kit with code FIRST20",
        "ctaText": cta,
    }
    return ProductFields.model_validate({**values, **changes})


def media_request(identifier: str) -> dict[str, object]:
    return {
        "id": identifier,
        "role": "background",
        "description": "A calm kitchen.",
        "aspects": [ASPECT],
        "altText": "A kitchen.",
    }
