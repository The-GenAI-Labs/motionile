from collections.abc import Sequence
from typing import Final

from motionile.engine.ai.captions.models import CaptionIssue, CaptionLimits, CaptionOutput
from motionile.engine.ai.captions.profiles import PlatformProfile
from motionile.engine.ai.material import PostMaterial
from motionile.engine.ai.post_blocks import brand_block, instruction_block, scene_blocks, source_blocks, video_lines
from motionile.engine.ai.prompts.delimit import DataBoundary, delimit
from motionile.engine.brand import BrandCopyRules

NONE: Final = "none"


def yes_no(value: bool) -> str:
    return "yes" if value else "no"


def context_lines(material: PostMaterial, limits: CaptionLimits, profile: PlatformProfile) -> list[str]:
    lines = [
        "task: caption",
        f"platform: {limits.platform}",
        f"platformStyle: {profile.guidance}",
        *video_lines(material),
        f"captionMax: {limits.caption_max}",
        f"counting: {limits.counting}",
        f"titleMax: {limits.title_max if limits.title_max is not None else NONE}",
        f"hashtagMax: {limits.hashtag_cap}",
        f"hashtagsInline: {yes_no(profile.inline_hashtags)}",
        f"chapterTitles: {yes_no(profile.chapters)}",
    ]
    if profile.chapters:
        lines.append(f"chapterSceneIds: {', '.join(scene.scene_id for scene in material.scenes)}")
    return lines


def retry_blocks(previous: CaptionOutput, issues: Sequence[CaptionIssue], boundary: DataBoundary) -> list[str]:
    return [
        delimit("previous_attempt", previous.model_dump_json(by_alias=True), boundary=boundary),
        delimit("issues", "\n".join(issue.line() for issue in issues), boundary=boundary),
    ]


def caption_blocks(  # noqa: PLR0913
    material: PostMaterial,
    limits: CaptionLimits,
    profile: PlatformProfile,
    *,
    tone: str | None,
    instructions: str | None,
    boundary: DataBoundary,
    brand: BrandCopyRules | None = None,
    previous: CaptionOutput | None = None,
    issues: Sequence[CaptionIssue] = (),
) -> list[str]:
    blocks = [
        delimit("context", "\n".join(context_lines(material, limits, profile)), boundary=boundary),
        *scene_blocks(material, boundary),
        *source_blocks(material.cited_sources, boundary),
        *brand_block(brand, boundary),
        *instruction_block(tone, instructions, boundary),
    ]
    if previous is not None and issues:
        blocks.extend(retry_blocks(previous, issues, boundary))
    return blocks
