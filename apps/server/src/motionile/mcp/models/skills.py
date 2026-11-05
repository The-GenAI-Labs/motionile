from typing import Literal

from pydantic import Field, JsonValue

from motionile.mcp.models.common import PageInfo, PageInput, Slug, ToolInput, ToolOutput

type SkillLayer = Literal["style", "visual", "domain"]
type SkillOwner = Literal["system", "user"]
type GuideSection = Literal["all", "guide", "runtime_contract", "storyboard_schema", "scene_module_schema"]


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


class GetAuthoringGuideInput(ToolInput):
    section: GuideSection = Field(default="all", description="Return one part of the guide, or all of it")


class AuthoringGuide(ToolOutput):
    runtime_version: str
    guide: str | None
    runtime_contract: str | None
    storyboard_schema: dict[str, JsonValue] | None
    scene_module_schema: dict[str, JsonValue] | None
    resources: list[str]
