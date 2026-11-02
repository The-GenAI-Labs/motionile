import re
from typing import Final

VIDEO_PLACEHOLDER: Final = "[[motionile:video]]"
VIDEO_ATTRIBUTE: Final = "data-motionile-video"
VIDEO_ATTRIBUTE_VALUE: Final = "placeholder"
VIDEO_PLACEHOLDER_HTML: Final = f'<div {VIDEO_ATTRIBUTE}="{VIDEO_ATTRIBUTE_VALUE}"></div>'
PLACEHOLDER_LINE: Final = re.compile(rf"^[ \t]*{re.escape(VIDEO_PLACEHOLDER)}[ \t]*$", re.MULTILINE)


def has_video_placeholder(content: str) -> bool:
    return VIDEO_PLACEHOLDER in content or VIDEO_PLACEHOLDER_HTML in content


def replace_video_placeholder(content: str, replacement: str) -> str:
    substituted = content.replace(VIDEO_PLACEHOLDER_HTML, replacement)
    return PLACEHOLDER_LINE.sub(lambda _: replacement, substituted)


def remove_video_placeholder(content: str) -> str:
    return replace_video_placeholder(content, "")
