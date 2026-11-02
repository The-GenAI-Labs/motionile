from collections.abc import Sequence
from typing import Final

from motionile.engine.ai.captions.models import CaptionIssue, CaptionLimits, CaptionOutput
from motionile.engine.ai.captions.profiles import PlatformProfile
from motionile.engine.ai.material import PostMaterial
from motionile.engine.ai.post_blocks import instruction_block, scene_blocks, source_blocks, video_lines
from motionile.engine.ai.prompts.delimit import delimit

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


def retry_blocks(previous: CaptionOutput, issues: Sequence[CaptionIssue]) -> list[str]:
    return [
        delimit("previous_attempt", previous.model_dump_json(by_alias=True)),
        delimit("issues", "\n".join(issue.line() for issue in issues)),
    ]


def caption_blocks(  # noqa: PLR0913
    material: PostMaterial,
    limits: CaptionLimits,
    profile: PlatformProfile,
    *,
    tone: str | None,
    instructions: str | None,
    previous: CaptionOutput | None = None,
    issues: Sequence[CaptionIssue] = (),
) -> list[str]:
    blocks = [
        delimit("context", "\n".join(context_lines(material, limits, profile))),
        *scene_blocks(material),
        *source_blocks(material.cited_sources),
        *instruction_block(tone, instructions),
    ]
    if previous is not None and issues:
        blocks.extend(retry_blocks(previous, issues))
    return blocks
