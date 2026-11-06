from pydantic import Field

from motionile.mcp.models.common import PageInfo, PageInput, ToolOutput


class ListBrandProfilesInput(PageInput):
    pass


class BrandColors(ToolOutput):
    background: str
    surface: str
    text: str
    muted: str
    accent: str
    secondary: str


class BrandProfileItem(ToolOutput):
    id: str = Field(description="Pass as options.brandProfileId to create_video or estimate")
    name: str
    is_default: bool = Field(description="Applied to new videos when options.brandProfileId is omitted")
    niche: str | None
    audience: str | None
    tone: str
    language: str
    colors: BrandColors
    heading_font: str
    body_font: str
    has_logo: bool
    intro: bool = Field(description="The video opens with the logo reveal")
    end_card: bool = Field(description="The video ends with the brand end card and its call to action")
    watermark: bool
    default_hashtags: list[str]
    pronunciations: int = Field(description="How many custom pronunciations the narration applies")
    web_url: str


class BrandProfileList(PageInfo):
    profiles: list[BrandProfileItem]
    manage_url: str
