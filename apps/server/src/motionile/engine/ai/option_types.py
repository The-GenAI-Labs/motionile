from typing import Annotated, Literal

from pydantic import StringConstraints

MIN_DURATION_SECONDS = 10
MAX_DURATION_SECONDS = 120
MAX_ASPECTS = 3
SLUG_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*$"
DEFAULT_VIDEO_TYPE = "educational-explainer"

type AspectName = Literal["16:9", "9:16", "1:1"]
type Slug = Annotated[str, StringConstraints(strip_whitespace=True, pattern=SLUG_PATTERN, max_length=64)]
