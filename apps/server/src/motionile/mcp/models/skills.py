from typing import Literal

from pydantic import Field, JsonValue

from motionile.mcp.models.common import PageInfo, PageInput, Slug, ToolInput, ToolOutput

type SkillLayer = Literal["style", "visual", "domain", "format"]
type SkillOwner = Literal["system", "user"]
type GuideSection = Literal[
    "all",
    "guide",
    "runtime_contract",
    "storyboard_schema",
    "scene_module_schema",
    "runtime_one_two_contract",
    "scene_module_v2_schema",
    "library_registry",
    "component_catalog",
    "library_selection",
]


class ListStylesInput(ToolInput):
    pass


class StylePalette(ToolOutput):
    background: str
    surface: str
    text: str
    accent: str


class StyleItem(ToolOutput):
    slug: str
    name: str
    description: str
    owner: SkillOwner
    palette: StylePalette | None


class StyleList(ToolOutput):
    styles: list[StyleItem]


class ListSkillsInput(PageInput):
    layer: SkillLayer | None = Field(default=None, description="Only skills of this layer")


class SkillItem(ToolOutput):
    slug: str
    name: str
    description: str
    layer: str
    owner: SkillOwner
    enabled: bool
    resource_uri: str


class SkillList(PageInfo):
    skills: list[SkillItem]


class GetSkillInput(ToolInput):
    slug: Slug = Field(description="Skill slug from list_skills")


class SkillDocument(ToolOutput):
    slug: str
    name: str
    description: str
    layer: str
    owner: SkillOwner
    version: int | None
    content_kind: Literal["full", "public_summary", "unavailable"]
    content: str | None


class ListFormatsInput(ToolInput):
    pass


class FormatItem(ToolOutput):
    slug: str = Field(description="Pass as options.videoType to create_video and estimate")
    title: str
    description: str
    duration_presets_seconds: list[int] = Field(description="Allowed durations; durationSeconds must stay within them")
    default_aspects: list[str]
    fields_kind: str = Field(
        description="The options.formatFields kind this type needs: none, product, event, data_table or quotes"
    )
    promotional: bool = Field(description="States only claims found in the user's input or cited sources")
    hook_window_ms: int | None
    single_cta: bool
    numbered_steps: bool
    max_media_requests: int
    is_default: bool


class FormatList(ToolOutput):
    formats: list[FormatItem]
    default_video_type: str


class GetAuthoringGuideInput(ToolInput):
    section: GuideSection = Field(default="all", description="Return one part of the guide, or all of it")


class AuthoringGuide(ToolOutput):
    runtime_version: str
    guide: str | None
    runtime_contract: str | None
    storyboard_schema: dict[str, JsonValue] | None
    scene_module_schema: dict[str, JsonValue] | None
    runtime_one_two_contract: str | None = None
    scene_module_v2_schema: dict[str, JsonValue] | None = None
    library_registry: dict[str, JsonValue] | None = None
    component_catalog: dict[str, JsonValue] | None = None
    library_selection: str | None = None
    resources: list[str]
