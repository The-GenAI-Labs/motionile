from collections.abc import Sequence
from typing import Final

from motionile.engine.ai.articles.models import ArticleIssue, ArticleOutput
from motionile.engine.ai.captions.models import CaptionLimits
from motionile.engine.ai.material import PostMaterial
from motionile.engine.ai.post_blocks import brand_block, instruction_block, scene_blocks, source_blocks, video_lines
from motionile.engine.ai.prompts.delimit import DataBoundary, delimit
from motionile.engine.brand import BrandCopyRules

NONE: Final = "none"
ARTICLE_GUIDANCE: Final = (
    "A clear explanatory blog post that follows the video: an engaging introduction, one section per scene in "
    "the order of the video, short paragraphs in plain Markdown, key takeaways and tags. No filler and no "
    "claims beyond the video and its sources."
)


def context_lines(material: PostMaterial, limits: CaptionLimits, excerpt_max: int) -> list[str]:
    code_scenes = [scene.scene_id for scene in material.spoken_scenes if scene.code_lines]
    return [
        "task: article",
        f"platform: {limits.platform}",
        f"platformStyle: {ARTICLE_GUIDANCE}",
        *video_lines(material),
        f"titleMax: {limits.title_max if limits.title_max is not None else NONE}",
        f"excerptMax: {excerpt_max}",
        f"counting: {limits.counting}",
        f"tagMax: {limits.hashtag_cap}",
        f"sectionSceneIds: {', '.join(scene.scene_id for scene in material.spoken_scenes)}",
        f"codeSceneIds: {', '.join(code_scenes) if code_scenes else NONE}",
        f"sourcesCited: {'yes' if material.cited_sources else 'no'}",
    ]


def retry_blocks(previous: ArticleOutput, issues: Sequence[ArticleIssue], boundary: DataBoundary) -> list[str]:
    return [
        delimit("previous_attempt", previous.model_dump_json(by_alias=True), boundary=boundary),
        delimit("issues", "\n".join(issue.line() for issue in issues), boundary=boundary),
    ]


def article_blocks(  # noqa: PLR0913
    material: PostMaterial,
    limits: CaptionLimits,
    excerpt_max: int,
    *,
    tone: str | None,
    instructions: str | None,
    boundary: DataBoundary,
    brand: BrandCopyRules | None = None,
    previous: ArticleOutput | None = None,
    issues: Sequence[ArticleIssue] = (),
) -> list[str]:
    blocks = [
        delimit("context", "\n".join(context_lines(material, limits, excerpt_max)), boundary=boundary),
        *scene_blocks(material, boundary),
        *source_blocks(material.cited_sources, boundary),
        *brand_block(brand, boundary),
        *instruction_block(tone, instructions, boundary),
    ]
    if previous is not None and issues:
        blocks.extend(retry_blocks(previous, issues, boundary))
    return blocks
