import unicodedata
from typing import Annotated, Final, Literal, Self
from uuid import UUID

from pydantic import BeforeValidator, Field, StringConstraints, field_validator, model_validator

from motionile.engine.ai.base import AiModel
from motionile.engine.ai.job_options import LanguageCode, Slug

BRAND_TOKENS_VERSION: Final[Literal[1]] = 1
HEX_COLOR_PATTERN: Final = r"^#[0-9A-F]{6}$"
FONT_FAMILY_PATTERN: Final = r"^[A-Za-z0-9][A-Za-z0-9 ]{0,79}$"
MAX_DEFAULT_HASHTAGS: Final = 30
MAX_BANNED_WORDS: Final = 200
MAX_PRONUNCIATIONS: Final = 200
MAX_LOGO_VARIANTS: Final = 8
MAX_LOGO_PIXELS: Final = 4096


def upper_case(value: object) -> object:
    return value.strip().upper() if isinstance(value, str) else value


type HexColor = Annotated[str, BeforeValidator(upper_case), StringConstraints(pattern=HEX_COLOR_PATTERN)]
type FontFamily = Annotated[str, StringConstraints(strip_whitespace=True, pattern=FONT_FAMILY_PATTERN)]
type TonePreset = Literal["friendly", "professional", "playful", "bold", "calm", "authoritative", "custom"]
type CaptionBackground = Literal["box", "outline", "none"]
type CaptionPosition = Literal["bottom", "middle", "top"]
type WatermarkPosition = Literal["top-left", "top-right", "bottom-left", "bottom-right"]
type IntroMotion = Literal["fade", "scale", "slide"]
type LogoVariant = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[a-z][a-z0-9-]{0,31}$")]
type CallToAction = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
type Handle = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[^\s<>\"']{1,40}$")]
type EndCardUrl = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=200, pattern=r"^https://[^\s<>\"']+$")
]
type Hashtag = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[^\s#,]{1,100}$")]
type BannedWord = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
type ToneNotes = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
type Audience = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
type Niche = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
type PronouncedTerm = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
type SpokenForm = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]

ZERO_WIDTH_NON_JOINER: Final = chr(0x200C)
ZERO_WIDTH_JOINER: Final = chr(0x200D)
JOINERS: Final = frozenset({ZERO_WIDTH_NON_JOINER, ZERO_WIDTH_JOINER})


def is_hidden_character(character: str) -> bool:
    return unicodedata.category(character).startswith("C") and character not in JOINERS


TONE_PRESETS: Final[tuple[TonePreset, ...]] = (
    "friendly",
    "professional",
    "playful",
    "bold",
    "calm",
    "authoritative",
    "custom",
)


class BrandPalette(AiModel):
    background: HexColor
    surface: HexColor
    text: HexColor
    muted_text: HexColor
    accent: HexColor
    secondary: HexColor


class CaptionStyle(AiModel):
    font: Slug
    size_percent: Annotated[int, Field(ge=80, le=140)] = 100
    text_color: HexColor
    background: CaptionBackground = "box"
    background_color: HexColor
    background_opacity_percent: Annotated[int, Field(ge=0, le=100)] = 70
    position: CaptionPosition = "bottom"


class Watermark(AiModel):
    enabled: bool = False
    position: WatermarkPosition = "bottom-right"
    opacity_percent: Annotated[int, Field(ge=10, le=80)] = 40
    scale_percent: Annotated[int, Field(ge=5, le=20)] = 10


class IntroSpec(AiModel):
    enabled: bool = False
    duration_ms: Annotated[int, Field(ge=1000, le=3000)] = 2000
    motion: IntroMotion = "fade"


class EndCard(AiModel):
    enabled: bool = False
    cta_text: CallToAction | None = None
    handle: Handle | None = None
    url: EndCardUrl | None = None
    duration_ms: Annotated[int, Field(ge=2000, le=5000)] = 3000
    show_credits: bool = True

    @model_validator(mode="after")
    def an_enabled_card_has_a_call_to_action(self) -> Self:
        if self.enabled and self.cta_text is None:
            raise ValueError("an enabled end card needs its call to action text")
        return self


class Pronunciation(AiModel):
    term: PronouncedTerm
    spoken_as: SpokenForm | None = None
    ipa: SpokenForm | None = None
    case_sensitive: bool = True
    whole_word: bool = True

    @field_validator("term", "spoken_as", "ipa")
    @classmethod
    def normalized_to_nfc(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if any(is_hidden_character(character) for character in value):
            raise ValueError("pronunciation entries must not contain control, private or bidirectional characters")
        return unicodedata.normalize("NFC", value)

    @model_validator(mode="after")
    def says_how_to_pronounce(self) -> Self:
        if self.spoken_as is None and self.ipa is None:
            raise ValueError("a pronunciation needs a spoken form or an IPA transcription")
        return self


class LogoRef(AiModel):
    asset_id: UUID
    width: Annotated[int, Field(ge=1, le=MAX_LOGO_PIXELS)]
    height: Annotated[int, Field(ge=1, le=MAX_LOGO_PIXELS)]
    variants: Annotated[dict[LogoVariant, UUID], Field(max_length=MAX_LOGO_VARIANTS)] = Field(
        default_factory=dict[LogoVariant, UUID]
    )


class BrandTokens(AiModel):
    version: Literal[1] = BRAND_TOKENS_VERSION
    palette: BrandPalette
    heading_family: FontFamily
    body_family: FontFamily
    logo: LogoRef | None = None
    watermark: Watermark = Field(default_factory=Watermark)
    intro: IntroSpec = Field(default_factory=IntroSpec)
    end_card: EndCard = Field(default_factory=EndCard)
    caption_style: CaptionStyle

    @model_validator(mode="after")
    def logo_features_need_a_logo(self) -> Self:
        if self.logo is None and (self.watermark.enabled or self.intro.enabled):
            raise ValueError("a logo watermark or logo-reveal intro needs a logo")
        return self


class BrandCopyRules(AiModel):
    tone_preset: TonePreset
    tone_notes: ToneNotes | None = None
    audience: Audience | None = None
    niche: Niche | None = None
    language: LanguageCode
    default_hashtags: Annotated[list[Hashtag], Field(max_length=MAX_DEFAULT_HASHTAGS)] = Field(
        default_factory=list[str]
    )
    banned_words: Annotated[list[BannedWord], Field(max_length=MAX_BANNED_WORDS)] = Field(default_factory=list[str])
    end_card: EndCard = Field(default_factory=EndCard)

    @model_validator(mode="after")
    def custom_tone_is_described(self) -> Self:
        if self.tone_preset == "custom" and self.tone_notes is None:
            raise ValueError("a custom tone needs tone notes")
        return self
