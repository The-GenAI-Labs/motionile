from collections.abc import Sequence
from typing import Final

from motionile.engine.ai.captions.brand import brand_lines
from motionile.engine.ai.material import PostMaterial, SceneMaterial, SourceMaterial, format_timestamp
from motionile.engine.ai.prompts.delimit import DataBoundary, delimit
from motionile.engine.brand import BrandCopyRules

MAX_PASSAGE_CHARS: Final = 1_500
MAX_SOURCE_CHARS: Final = 6_000
MAX_INSTRUCTION_CHARS: Final = 1_000
MAX_TONE_CHARS: Final = 120


def scene_block(scene: SceneMaterial) -> str:
    lines = [f"scene: {scene.scene_id}", f"starts: {format_timestamp(scene.start_ms)}", f"goal: {scene.goal}"]
    lines.append(f"narration: {scene.narration}")
    if scene.on_screen_text:
        lines.append("onScreenText:")
        lines.extend(f"- {line}" for line in scene.on_screen_text)
    if scene.key_terms:
        lines.append(f"keyTerms: {', '.join(scene.key_terms)}")
    if scene.code_lines:
        lines.append("codeShownOnScreen: yes")
    if scene.citations:
        lines.append(f"cites: {', '.join(scene.citations)}")
    return "\n".join(lines)


def scene_blocks(material: PostMaterial, boundary: DataBoundary) -> list[str]:
    return [delimit("narration", scene_block(scene), boundary=boundary) for scene in material.scenes]


def source_blocks(sources: Sequence[SourceMaterial], boundary: DataBoundary) -> list[str]:
    blocks: list[str] = []
    budget = MAX_SOURCE_CHARS
    for source in sources:
        if budget <= 0:
            break
        text = source.text[: min(MAX_PASSAGE_CHARS, budget)]
        budget -= len(text)
        attributes = {"id": source.chunk_id, "source": source.title}
        if source.heading:
            attributes["heading"] = source.heading
        blocks.append(delimit("reference_document", text, boundary=boundary, attributes=attributes))
    return blocks


def instruction_text(tone: str | None, instructions: str | None) -> str | None:
    lines: list[str] = []
    if tone:
        lines.append(f"tone: {tone[:MAX_TONE_CHARS]}")
    if instructions:
        lines.append(f"instructions: {instructions[:MAX_INSTRUCTION_CHARS]}")
    return "\n".join(lines) or None


def instruction_block(tone: str | None, instructions: str | None, boundary: DataBoundary) -> list[str]:
    text = instruction_text(tone, instructions)
    return [delimit("revision_instructions", text, boundary=boundary)] if text is not None else []


def brand_block(rules: BrandCopyRules | None, boundary: DataBoundary) -> list[str]:
    if rules is None:
        return []
    return [delimit("brand_profile", "\n".join(brand_lines(rules)), boundary=boundary)]


def video_lines(material: PostMaterial) -> list[str]:
    return [
        f"videoTitle: {material.title}",
        f"videoSummary: {material.summary}",
        f"language: {material.language}",
        f"audienceLevel: {material.audience_level}",
        f"durationSeconds: {material.total_seconds}",
        f"sceneCount: {len(material.spoken_scenes)}",
    ]
