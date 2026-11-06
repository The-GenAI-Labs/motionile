from pydantic import Field

from motionile.core.schemas import ResponseModel
from motionile.engine.ai.formats import DEFAULT_VIDEO_TYPE, FieldsKind, FormatSpec
from motionile.engine.ai.job_options import AspectName


class FormatSummary(ResponseModel):
    slug: str = Field(description="The video type, sent as videoType when a job is created")
    title: str
    description: str
    duration_presets_s: list[int] = Field(description="Suggested durations in seconds; a job must stay within them")
    default_aspects: list[AspectName]
    fields_kind: FieldsKind = Field(description="Which formatFields the video type needs; none takes no fields")
    promotional: bool = Field(description="Promotional types state only claims from the input or cited sources")
    hook_window_ms: int | None = Field(description="Time by which the opening hook must land, when the type has one")
    single_cta: bool = Field(description="The call-to-action text from formatFields appears once, in the last scene")
    numbered_steps: bool = Field(description="Step or item scenes carry consecutive numbers on screen")
    max_media_requests: int = Field(description="Media items a storyboard of this type may request")
    example_thumbnail: str = Field(description="Site-relative path of the example thumbnail")
    is_default: bool

    @classmethod
    def of(cls, spec: FormatSpec) -> "FormatSummary":
        return cls(
            slug=spec.slug,
            title=spec.title,
            description=spec.description,
            duration_presets_s=list(spec.duration_presets_s),
            default_aspects=list(spec.default_aspects),
            fields_kind=spec.fields_kind,
            promotional=spec.promotional,
            hook_window_ms=spec.hook_window_ms,
            single_cta=spec.single_cta,
            numbered_steps=spec.numbered_steps,
            max_media_requests=spec.max_media_requests,
            example_thumbnail=spec.example_thumbnail,
            is_default=spec.slug == DEFAULT_VIDEO_TYPE,
        )


class FormatListView(ResponseModel):
    items: list[FormatSummary]
    default_video_type: str = DEFAULT_VIDEO_TYPE
