from dataclasses import dataclass
from functools import cache
from importlib.resources import files
from typing import Any, Final

APP_MIME_TYPE: Final = "text/html;profile=mcp-app"
VIDEO_CARD_URI: Final = "ui://motionile/video-card@1"
STORYBOARD_REVIEW_URI: Final = "ui://motionile/storyboard-review@1"
PUBLISH_PREVIEW_URI: Final = "ui://motionile/publish-preview@1"
OPENAI_TEMPLATE_KEY: Final = "openai/outputTemplate"


@dataclass(frozen=True)
class UiResource:
    uri: str
    name: str
    title: str
    description: str
    file_name: str


UI_RESOURCES: Final = (
    UiResource(
        VIDEO_CARD_URI,
        "video-card",
        "Video card",
        "Shows a video's progress, then plays it inline with an aspect switcher.",
        "video_card.html",
    ),
    UiResource(
        STORYBOARD_REVIEW_URI,
        "storyboard-review",
        "Storyboard review",
        "Lists the storyboard scenes so the user can edit narration and approve.",
        "storyboard_review.html",
    ),
    UiResource(
        PUBLISH_PREVIEW_URI,
        "publish-preview",
        "Publish preview",
        "Shows each target's caption and the credits, with a confirm action.",
        "publish_preview.html",
    ),
)
UI_BY_URI: Final = {resource.uri: resource for resource in UI_RESOURCES}


@cache
def ui_document(uri: str) -> str:
    resource = UI_BY_URI[uri]
    return files("motionile.mcp.ui").joinpath(resource.file_name).read_text(encoding="utf-8")


def tool_ui_meta(uri: str) -> dict[str, Any]:
    return {"ui": {"resourceUri": uri}, OPENAI_TEMPLATE_KEY: uri}


def resource_ui_meta(media_origin: str | None) -> dict[str, Any]:
    csp: dict[str, list[str]] = {"resourceDomains": [media_origin]} if media_origin else {"resourceDomains": []}
    return {"ui": {"csp": csp, "prefersBorder": True}}
