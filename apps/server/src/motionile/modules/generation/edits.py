import hashlib

from motionile.engine.ai.storyboard import StoryboardScene
from motionile.engine.ai.storyboard_v3 import MediaRequest, SceneV3, StoryboardV3
from motionile.engine.ai.storyboards import AnyStoryboard

DIGEST_CHARS = 16


def scene_texts(scene: StoryboardScene | SceneV3) -> set[str]:
    texts = {scene.goal, scene.narration, scene.visual_brief}
    texts.update(scene.layout_notes.values())
    texts.update(scene.key_terms)
    texts.update(scene.on_screen_text)
    return texts


def media_texts(request: MediaRequest) -> set[str]:
    texts = {request.description, request.alt_text}
    if request.mood is not None:
        texts.add(request.mood)
    if request.selection.description_override is not None:
        texts.add(request.selection.description_override)
    return texts


def storyboard_texts(storyboard: AnyStoryboard) -> set[str]:
    texts = {storyboard.title, storyboard.summary}
    for scene in storyboard.scenes:
        texts.update(scene_texts(scene))
    if isinstance(storyboard, StoryboardV3):
        for scene in storyboard.scenes:
            for request in scene.media_requests:
                texts.update(media_texts(request))
        texts.update(claim.text for claim in storyboard.claims)
    return {text for text in texts if text}


def changed_texts(previous: AnyStoryboard, edited: AnyStoryboard) -> list[str]:
    return sorted(storyboard_texts(edited) - storyboard_texts(previous))


def instructions_digest(instructions: str) -> str:
    return hashlib.sha256(instructions.encode("utf-8")).hexdigest()[:DIGEST_CHARS]
