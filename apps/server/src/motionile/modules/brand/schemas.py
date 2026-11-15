from datetime import datetime
from typing import Annotated, Final, Literal, Self
from uuid import UUID

from pydantic import BeforeValidator, Field, StringConstraints, model_validator

from motionile.core.schemas import CursorPage, PageQuery, ResponseModel, StrictModel
from motionile.engine.ai.job_options import LanguageCode, Slug
from motionile.engine.brand import (
    MAX_BANNED_WORDS,
    MAX_DEFAULT_HASHTAGS,
    MAX_PRONUNCIATIONS,
    BrandPalette,
    CaptionStyle,
    EndCard,
    IntroSpec,
    Pronunciation,
    TonePreset,
    Watermark,
)
from motionile.engine.brand.types import Audience, BannedWord, Hashtag, Niche, PronouncedTerm, SpokenForm, ToneNotes
from motionile.modules.brand.font_catalog import DEFAULT_BODY_FONT, DEFAULT_HEADING_FONT, FontCategory, FontScript

MAX_PREVIEW_SAMPLE_CHARS: Final = 200
DEFAULT_PALETTE: Final = BrandPalette(
    background="#0A0A0A",
    surface="#171717",
    text="#FAFAFA",
    muted_text="#A3A3A3",
    accent="#E5E5E5",
    secondary="#8A8A8A",
)
DEFAULT_CAPTION_STYLE: Final = CaptionStyle(
    font=DEFAULT_BODY_FONT,
    text_color="#FFFFFF",
    background="box",
    background_color="#000000",
    background_opacity_percent=60,
    position="bottom",
)


def without_hash(value: object) -> object:
    return value.strip().lstrip("#") if isinstance(value, str) else value


type ProfileName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
type HashtagInput = Annotated[Hashtag, BeforeValidator(without_hash)]
type HashtagList = Annotated[list[HashtagInput], Field(max_length=MAX_DEFAULT_HASHTAGS)]
type BannedWordList = Annotated[list[BannedWord], Field(max_length=MAX_BANNED_WORDS)]
type PronunciationList = Annotated[list[Pronunciation], Field(max_length=MAX_PRONUNCIATIONS)]
type SampleText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_PREVIEW_SAMPLE_CHARS)
]
type BrandHttpsUrl = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000, pattern=r"^https://\S+$")]
type LicenseName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
type ReservedFontName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
type SyncStatus = Literal["none", "pending", "synced", "failed"]
type PreviewMethod = Literal["dictionary", "substitution", "none"]

NULLABLE_PROFILE_FIELDS: Final = frozenset({"niche", "audience", "tone_notes"})
NULLABLE_FONT_FIELDS: Final = frozenset({"reserved_font_name"})


def require_change(model: StrictModel, nullable: frozenset[str]) -> None:
    if not model.model_fields_set:
        raise ValueError("at least one field must be set")
    for name in model.model_fields_set - nullable:
        if getattr(model, name) is None:
            raise ValueError(f"{name} must not be null")


class BrandProfileCreateRequest(StrictModel):
    name: ProfileName
    is_default: bool = False
    niche: Niche | None = None
    audience: Audience | None = None
    tone_preset: TonePreset = "friendly"
    tone_notes: ToneNotes | None = None
    language: LanguageCode = "en"
    palette: BrandPalette = DEFAULT_PALETTE
    heading_font: Slug = DEFAULT_HEADING_FONT
    body_font: Slug = DEFAULT_BODY_FONT
    intro: IntroSpec = Field(default_factory=IntroSpec)
    watermark: Watermark = Field(default_factory=Watermark)
    caption_style: CaptionStyle = DEFAULT_CAPTION_STYLE
    end_card: EndCard = Field(default_factory=EndCard)
    default_hashtags: HashtagList = Field(default_factory=list[str])
    banned_words: BannedWordList = Field(default_factory=list[str])
    pronunciations: PronunciationList = Field(default_factory=list[Pronunciation])

    @model_validator(mode="after")
    def custom_tone_is_described(self) -> Self:
        if self.tone_preset == "custom" and self.tone_notes is None:
            raise ValueError("a custom tone needs tone notes")
        return self


class BrandProfileUpdateRequest(StrictModel):
    name: ProfileName | None = None
    niche: Niche | None = None
    audience: Audience | None = None
    tone_preset: TonePreset | None = None
    tone_notes: ToneNotes | None = None
    language: LanguageCode | None = None
    palette: BrandPalette | None = None
    heading_font: Slug | None = None
    body_font: Slug | None = None
    intro: IntroSpec | None = None
    watermark: Watermark | None = None
    caption_style: CaptionStyle | None = None
    end_card: EndCard | None = None
    default_hashtags: HashtagList | None = None
    banned_words: BannedWordList | None = None
    pronunciations: PronunciationList | None = None

    @model_validator(mode="after")
    def changes_something(self) -> Self:
        require_change(self, NULLABLE_PROFILE_FIELDS)
        return self


class BrandProfileListQuery(PageQuery):
    pass


class ContrastCheckView(ResponseModel):
    pair: str
    foreground: str
    background: str
    ratio: float
    target: float
    passes: bool
    adjusted: bool


class ContrastReportView(ResponseModel):
    passes: bool
    checks: list[ContrastCheckView]


class PaletteCheckRequest(StrictModel):
    palette: BrandPalette
    caption_style: CaptionStyle | None = None


class SwatchView(ResponseModel):
    color: str
    share: float


class PaletteSuggestionView(ResponseModel):
    palette: BrandPalette
    report: ContrastReportView
    swatches: list[SwatchView]
    warnings: list[str]


class LogoView(ResponseModel):
    asset_id: UUID
    format: Literal["png", "svg"]
    width: int
    height: int
    url: str
    thumbnail_url: str
    svg_url: str | None = None
    expires_at: datetime


class PronunciationSyncView(ResponseModel):
    status: SyncStatus
    provider: str | None = None
    synced_at: datetime | None = None


class BrandProfileView(ResponseModel):
    id: UUID
    name: str
    is_default: bool
    niche: str | None
    audience: str | None
    tone_preset: TonePreset
    tone_notes: str | None
    language: str
    palette: BrandPalette
    heading_font: str
    body_font: str
    logo: LogoView | None
    intro: IntroSpec
    watermark: Watermark
    caption_style: CaptionStyle
    end_card: EndCard
    default_hashtags: list[str]
    banned_words: list[str]
    pronunciations: list[Pronunciation]
    pronunciation_sync: PronunciationSyncView
    created_at: datetime
    updated_at: datetime


class BrandProfilePage(CursorPage[BrandProfileView]):
    pass


class BrandFontView(ResponseModel):
    key: str
    family: str
    category: FontCategory
    scripts: list[FontScript]
    weights: list[int]
    is_variable: bool
    license_name: str
    license_url: str
    upstream_url: str
    source_package: str
    source_version: str


class BrandFontList(ResponseModel):
    items: list[BrandFontView]


class AdminBrandFontView(BrandFontView):
    reserved_font_name: str | None
    is_enabled: bool
    sort_order: int
    profiles_using: int
    created_at: datetime
    updated_at: datetime


class AdminBrandFontList(ResponseModel):
    items: list[AdminBrandFontView]


class BrandFontUpdateRequest(StrictModel):
    is_enabled: bool | None = None
    sort_order: Annotated[int, Field(ge=0, le=32767)] | None = None
    category: FontCategory | None = None
    license_name: LicenseName | None = None
    license_url: BrandHttpsUrl | None = None
    reserved_font_name: ReservedFontName | None = None

    @model_validator(mode="after")
    def changes_something(self) -> Self:
        require_change(self, NULLABLE_FONT_FIELDS)
        return self


class PronunciationPreviewRequest(StrictModel):
    voice_id: UUID
    term: PronouncedTerm
    spoken_as: SpokenForm | None = None
    ipa: SpokenForm | None = None
    sample_text: SampleText | None = None

    @model_validator(mode="after")
    def says_how_to_pronounce(self) -> Self:
        if self.spoken_as is None and self.ipa is None:
            raise ValueError("a pronunciation needs a spoken form or an IPA transcription")
        return self


class PronunciationPreviewView(ResponseModel):
    audio_url: str
    expires_at: datetime
    duration_ms: int
    method: PreviewMethod


type BrandPreviewStatus = Literal["pending", "ready", "failed"]
type BrandPreviewScene = Literal["intro", "endCard"]
type BrandPreviewAspect = Literal["16:9", "9:16", "1:1"]


class BrandPreviewStillView(ResponseModel):
    scene: BrandPreviewScene
    aspect: BrandPreviewAspect
    url: str
    width: int
    height: int


class BrandPreviewView(ResponseModel):
    preview_id: UUID
    profile_id: UUID
    status: BrandPreviewStatus
    scenes: list[BrandPreviewScene]
    aspects: list[BrandPreviewAspect]
    stills: list[BrandPreviewStillView]
    error_code: str | None
    outdated: bool
    requested_at: datetime
    finished_at: datetime | None
    expires_at: datetime | None
