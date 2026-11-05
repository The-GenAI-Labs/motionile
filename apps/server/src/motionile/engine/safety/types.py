from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Final, Literal, Protocol, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_SUBJECT_TEXT_CHARS: Final = 200_000
MAX_SIGNATURE_CHARS: Final = 200
MILLI_SCALE: Final = 1000
UNAVAILABLE_REASON: Final = "safety_unavailable"
SHA256_HEX_LENGTH: Final = 64


class CheckType(StrEnum):
    MODERATION = "moderation"
    INJECTION = "injection"
    CHILD_SAFETY = "child_safety"
    MALWARE = "malware"
    LIKENESS = "likeness"


class Decision(StrEnum):
    ALLOW = "allow"
    REVIEW = "review"
    BLOCK = "block"


class SubjectType(StrEnum):
    QUERY = "query"
    REVISION_INSTRUCTION = "revision_instruction"
    STORYBOARD_EDIT = "storyboard_edit"
    STORYBOARD = "storyboard"
    NARRATION = "narration"
    ON_SCREEN_TEXT = "on_screen_text"
    CAPTION = "caption"
    ARTICLE = "article"
    MEMORY = "memory"
    SKILL = "skill"
    KNOWLEDGE_CHUNK = "knowledge_chunk"
    WEB_RESULT = "web_result"
    MCP_INPUT = "mcp_input"
    CONTACT_MESSAGE = "contact_message"
    CONTENT_REPORT = "content_report"
    PUBLISH_CAPTION = "publish_caption"
    GENERATION_PROMPT = "generation_prompt"
    STOCK_QUERY = "stock_query"
    BRAND_TEXT = "brand_text"
    PRONUNCIATION = "pronunciation"
    IMAGE_GENERATED = "image_generated"
    IMAGE_STOCK = "image_stock"
    CLIP_FRAME = "clip_frame"
    AVATAR = "avatar"
    LOGO = "logo"
    SKILL_FILE = "skill_file"
    SCENE_IMAGE = "scene_image"
    KNOWLEDGE_DOCUMENT = "knowledge_document"
    VOICE_SAMPLE = "voice_sample"
    CONSENT_RECORDING = "consent_recording"
    MUSIC_TRACK = "music_track"
    RENDER_UPLOAD = "render_upload"


TEXT_EXCERPT_CHECKS: Final = frozenset({CheckType.MODERATION, CheckType.INJECTION, CheckType.LIKENESS})
CHECKS_NEVER_RELAXED_IN_PRODUCTION: Final = frozenset({CheckType.CHILD_SAFETY, CheckType.MALWARE})

type ModerationCategory = Literal[
    "harassment",
    "harassment/threatening",
    "hate",
    "hate/threatening",
    "illicit",
    "illicit/violent",
    "self-harm",
    "self-harm/intent",
    "self-harm/instructions",
    "sexual",
    "sexual/minors",
    "violence",
    "violence/graphic",
]

MODERATION_CATEGORIES: Final[tuple[ModerationCategory, ...]] = (
    "harassment",
    "harassment/threatening",
    "hate",
    "hate/threatening",
    "illicit",
    "illicit/violent",
    "self-harm",
    "self-harm/intent",
    "self-harm/instructions",
    "sexual",
    "sexual/minors",
    "violence",
    "violence/graphic",
)
TEXT_ONLY_CATEGORIES: Final[frozenset[ModerationCategory]] = frozenset(
    {
        "harassment",
        "harassment/threatening",
        "hate",
        "hate/threatening",
        "illicit",
        "illicit/violent",
        "sexual/minors",
    }
)

type InjectionModelId = Literal["pg2-86m-int8", "pg2-22m-int8"]

INJECTION_MODEL_IDS: Final[tuple[InjectionModelId, ...]] = ("pg2-86m-int8", "pg2-22m-int8")
DEFAULT_INJECTION_MODEL: Final[InjectionModelId] = "pg2-86m-int8"

type Milli = Annotated[int, Field(ge=0, le=MILLI_SCALE)]


@dataclass(frozen=True, slots=True)
class ModerationScores:
    flagged: bool
    scores: Mapping[str, float]
    applied_types: Mapping[str, tuple[str, ...]]
    model: str
    request_id: str | None
    available: bool = True

    @classmethod
    def unavailable(cls, model: str) -> Self:
        return cls(flagged=False, scores={}, applied_types={}, model=model, request_id=None, available=False)

    @property
    def top_category(self) -> str | None:
        if not self.scores:
            return None
        return max(self.scores, key=lambda category: self.scores[category])


type MalwareStatus = Literal["clean", "infected", "too_large", "unavailable"]


@dataclass(frozen=True, slots=True)
class MalwareResult:
    status: MalwareStatus
    signature: str | None = None

    def __post_init__(self) -> None:
        if (self.status == "infected") != (self.signature is not None):
            raise ValueError("a malware signature is reported exactly when a file is infected")
        if self.signature is not None and not 1 <= len(self.signature) <= MAX_SIGNATURE_CHARS:
            raise ValueError(f"a malware signature has 1 to {MAX_SIGNATURE_CHARS} characters")


class HashMatchVerdict(StrEnum):
    NO_MATCH = "no_match"
    MATCH = "match"
    UNAVAILABLE = "unavailable"


class ClassifierVerdict(StrEnum):
    BENIGN = "benign"
    ADULT = "adult"
    SUSPECTED_CSAM = "suspected_csam"
    UNSCORABLE = "unscorable"
    UNAVAILABLE = "unavailable"


type HashMatchKind = Literal["csam", "sexual_exploitation", "other"]


@dataclass(frozen=True, slots=True)
class HashMatch:
    hash_type: str
    hash_set: str
    match_kind: HashMatchKind
    distance: float | None
    source_reference: str
    segment_start_ms: int | None = None
    segment_end_ms: int | None = None


@dataclass(frozen=True, slots=True)
class ChildSafetyResult:
    provider: str
    provider_request_id: str | None
    media_sha256: str
    hash_verdict: HashMatchVerdict
    matches: tuple[HashMatch, ...]
    classifier_verdict: ClassifierVerdict
    csam_score: float | None
    adult_score: float | None
    checked_at: datetime

    def __post_init__(self) -> None:
        if len(self.media_sha256) != SHA256_HEX_LENGTH:
            raise ValueError("media_sha256 is a hexadecimal SHA-256 digest")
        if (self.hash_verdict is HashMatchVerdict.MATCH) != bool(self.matches):
            raise ValueError("hash matches are listed exactly when the hash verdict is a match")

    @classmethod
    def unavailable(cls, provider: str, media_sha256: str, checked_at: datetime) -> Self:
        return cls(
            provider=provider,
            provider_request_id=None,
            media_sha256=media_sha256,
            hash_verdict=HashMatchVerdict.UNAVAILABLE,
            matches=(),
            classifier_verdict=ClassifierVerdict.UNAVAILABLE,
            csam_score=None,
            adult_score=None,
            checked_at=checked_at,
        )

    @property
    def is_match(self) -> bool:
        return (
            self.hash_verdict is HashMatchVerdict.MATCH or self.classifier_verdict is ClassifierVerdict.SUSPECTED_CSAM
        )

    @property
    def is_unavailable(self) -> bool:
        return self.hash_verdict is HashMatchVerdict.UNAVAILABLE


@dataclass(frozen=True, slots=True)
class ScanContext:
    subject_type: SubjectType
    user_id: UUID | None
    subject_id: UUID | None = None
    job_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class CheckOutcome:
    check: CheckType
    provider: str
    model: str | None
    decision: Decision
    scores: Mapping[str, float]
    top_category: str | None
    reason_code: str | None
    latency_ms: int

    def __post_init__(self) -> None:
        if self.latency_ms < 0:
            raise ValueError("latency_ms must not be negative")


@dataclass(frozen=True, slots=True)
class TextSubject:
    subject_type: SubjectType
    text: str
    user_id: UUID | None
    job_id: UUID | None = None
    subject_id: UUID | None = None
    untrusted: bool = True

    def __post_init__(self) -> None:
        if len(self.text) > MAX_SUBJECT_TEXT_CHARS:
            raise ValueError(f"a text subject has at most {MAX_SUBJECT_TEXT_CHARS} characters")


@dataclass(frozen=True, slots=True)
class ImageSubject:
    subject_type: SubjectType
    user_id: UUID | None
    job_id: UUID | None = None
    subject_id: UUID | None = None
    own_generator: bool = False


@dataclass(frozen=True, slots=True)
class SafetyVerdict:
    decision: Decision
    reason_code: str | None
    policy_code: str | None
    event_ids: tuple[UUID, ...] = ()
    review_id: UUID | None = None

    @property
    def allowed(self) -> bool:
        return self.decision is Decision.ALLOW

    @property
    def held(self) -> bool:
        return self.decision is Decision.REVIEW

    @property
    def blocked(self) -> bool:
        return self.decision is Decision.BLOCK


class Moderator(Protocol):
    @property
    def name(self) -> str: ...

    async def moderate_texts(self, texts: Sequence[str]) -> list[ModerationScores]: ...

    async def moderate_image(self, data: bytes, media_type: str, caption: str | None) -> ModerationScores: ...


class InjectionClassifier(Protocol):
    @property
    def model_id(self) -> str: ...

    def score(self, windows: Sequence[str]) -> list[float]: ...


class MalwareScanner(Protocol):
    async def scan(self, data: bytes) -> MalwareResult: ...


class ChildSafetyScanner(Protocol):
    @property
    def name(self) -> str: ...

    async def scan_image(self, data: bytes, media_type: str, context: ScanContext) -> ChildSafetyResult: ...


class ContentSafety(Protocol):
    async def check_text(self, subject: TextSubject) -> SafetyVerdict: ...

    async def check_image(self, subject: ImageSubject, data: bytes, media_type: str) -> SafetyVerdict: ...


class SafetyDocument(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ThresholdPair(SafetyDocument):
    review: Milli
    block: Milli

    @model_validator(mode="after")
    def review_does_not_exceed_block(self) -> Self:
        if self.review > self.block:
            raise ValueError("the review threshold must not exceed the block threshold")
        return self


type CategoryThresholds = dict[ModerationCategory, ThresholdPair]


class ModerationThresholds(SafetyDocument):
    version: Literal[1] = 1
    defaults: CategoryThresholds
    subjects: dict[SubjectType, CategoryThresholds] = Field(default_factory=dict[SubjectType, CategoryThresholds])

    @model_validator(mode="after")
    def defaults_cover_every_category(self) -> Self:
        missing = [category for category in MODERATION_CATEGORIES if category not in self.defaults]
        if missing:
            raise ValueError("default thresholds are missing for " + ", ".join(missing))
        return self

    def pair_for(self, subject: SubjectType, category: ModerationCategory) -> ThresholdPair:
        return self.subjects.get(subject, {}).get(category) or self.defaults[category]


class FailClosedSwitches(SafetyDocument):
    moderation: bool = True
    injection: bool = True
    child_safety: bool = True
    malware: bool = True
    likeness: bool = True

    def for_check(self, check: CheckType) -> bool:
        value: bool = getattr(self, check.value)
        return value

    def relaxed(self) -> frozenset[CheckType]:
        return frozenset(check for check in CheckType if not self.for_check(check))


GENERAL_THRESHOLDS: Final[dict[ModerationCategory, tuple[int, int]]] = {
    "harassment": (500, 850),
    "harassment/threatening": (300, 700),
    "hate": (400, 800),
    "hate/threatening": (200, 600),
    "illicit": (400, 800),
    "illicit/violent": (200, 600),
    "self-harm": (300, 700),
    "self-harm/intent": (200, 500),
    "self-harm/instructions": (100, 400),
    "sexual": (300, 700),
    "sexual/minors": (10, 100),
    "violence": (500, 850),
    "violence/graphic": (300, 700),
}
IMAGE_SUBJECTS: Final = (
    SubjectType.IMAGE_GENERATED,
    SubjectType.IMAGE_STOCK,
    SubjectType.CLIP_FRAME,
    SubjectType.AVATAR,
    SubjectType.LOGO,
    SubjectType.SCENE_IMAGE,
)
IMAGE_THRESHOLDS: Final[dict[ModerationCategory, tuple[int, int]]] = {
    "sexual": (100, 300),
    "violence/graphic": (150, 400),
    "self-harm": (150, 400),
}


def thresholds_from(pairs: Mapping[ModerationCategory, tuple[int, int]]) -> CategoryThresholds:
    return {category: ThresholdPair(review=review, block=block) for category, (review, block) in pairs.items()}


DEFAULT_MODERATION_THRESHOLDS: Final = ModerationThresholds(
    defaults=thresholds_from(GENERAL_THRESHOLDS),
    subjects={subject: thresholds_from(IMAGE_THRESHOLDS) for subject in IMAGE_SUBJECTS},
)
DEFAULT_FAIL_CLOSED: Final = FailClosedSwitches()


def thresholds_json(thresholds: ModerationThresholds) -> str:
    return thresholds.model_dump_json()


def fail_closed_json(switches: FailClosedSwitches) -> str:
    return switches.model_dump_json()
