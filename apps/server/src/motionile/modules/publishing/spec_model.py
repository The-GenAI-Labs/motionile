from datetime import date
from pathlib import Path
from typing import Annotated, Any, Self

import yaml
from pydantic import (
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    ValidationError,
    model_validator,
)
from pydantic.alias_generators import to_camel

from motionile.modules.media import Aspect
from motionile.modules.publishing.domain import ConnectionKind, ContentKind, CountingMethod, Platform

SETTING_NAME_PATTERN = r"^[a-z][a-z0-9_]{0,39}$"
MAX_URL_CHARS = 2048
SEED_SUFFIX = ".yaml"
HTTP_URL = TypeAdapter(AnyHttpUrl)

type SettingName = Annotated[str, StringConstraints(strip_whitespace=True, pattern=SETTING_NAME_PATTERN)]
type SourceUrl = Annotated[str, StringConstraints(strip_whitespace=True, min_length=12, max_length=MAX_URL_CHARS)]


class SpecMetadata(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
        extra="forbid",
        frozen=True,
    )

    source_urls: list[SourceUrl] = Field(min_length=1, max_length=20)
    verified_on: date
    notes: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]] = Field(
        default_factory=list[str], max_length=20
    )

    @model_validator(mode="after")
    def require_https_sources(self) -> Self:
        for url in self.source_urls:
            if not url.startswith("https://"):
                raise ValueError("source URLs must use https")
            HTTP_URL.validate_python(url)
        return self


class SpecLimits(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    display_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    aspects: list[Aspect] = Field(min_length=1, max_length=3)
    min_duration_ms: int = Field(default=0, ge=0)
    max_duration_ms: int = Field(gt=0)
    max_size_bytes: int = Field(gt=0)
    caption_max_chars: int = Field(gt=0)
    title_max_chars: int | None = Field(default=None, gt=0)
    hashtag_max: int | None = Field(default=None, ge=0)
    counting_method: CountingMethod = CountingMethod.CHARACTERS
    rate_limit_per_hour: int = Field(gt=0)
    rate_limit_per_day: int | None = Field(default=None, gt=0)
    account_limit_per_day: int | None = Field(default=None, gt=0)
    required_settings: list[SettingName] = Field(default_factory=list[str], max_length=20)
    api_version: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)] | None = None
    metadata: SpecMetadata

    @model_validator(mode="after")
    def require_consistent_values(self) -> Self:
        if self.min_duration_ms > self.max_duration_ms:
            raise ValueError("min_duration_ms must not exceed max_duration_ms")
        if len(set(self.aspects)) != len(self.aspects):
            raise ValueError("aspects must be unique")
        if len(set(self.required_settings)) != len(self.required_settings):
            raise ValueError("required_settings must be unique")
        return self

    def column_values(self) -> dict[str, Any]:
        return {
            "display_name": self.display_name,
            "aspects": [aspect.value for aspect in self.aspects],
            "min_duration_ms": self.min_duration_ms,
            "max_duration_ms": self.max_duration_ms,
            "max_size_bytes": self.max_size_bytes,
            "caption_max_chars": self.caption_max_chars,
            "title_max_chars": self.title_max_chars,
            "hashtag_max": self.hashtag_max,
            "counting_method": self.counting_method.value,
            "rate_limit_per_hour": self.rate_limit_per_hour,
            "rate_limit_per_day": self.rate_limit_per_day,
            "account_limit_per_day": self.account_limit_per_day,
            "required_settings": list(self.required_settings),
            "api_version": self.api_version,
            "metadata_": self.metadata.model_dump(mode="json"),
        }


class PlatformSpecSeed(SpecLimits):
    revision: int = Field(ge=1)
    platform: Platform
    kind: ConnectionKind
    content_kind: ContentKind

    @model_validator(mode="after")
    def require_known_shape(self) -> Self:
        if self.kind is not self.platform.kind:
            raise ValueError(f"{self.platform.value} connects with {self.platform.kind.value}")
        if self.content_kind is not self.platform.content_kind:
            raise ValueError(f"{self.platform.value} publishes {self.platform.content_kind.value}")
        return self

    def insert_values(self) -> dict[str, Any]:
        return {
            "platform": self.platform.value,
            "kind": self.kind.value,
            "content_kind": self.content_kind.value,
            "is_enabled": False,
            "seed_revision": self.revision,
            "version": 1,
            **self.column_values(),
        }


class SpecSeedError(Exception):
    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


def describe_validation_error(file: str, error: ValidationError) -> list[str]:
    return [
        f"{file}: {'.'.join(str(part) for part in item['loc']) or 'document'}: {item['msg']}"
        for item in error.errors(include_url=False)
    ]


def parse_spec_file(path: Path) -> PlatformSpecSeed:
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise SpecSeedError([f"{path.name}: not valid YAML ({type(error).__name__})"]) from error
    if not isinstance(document, dict):
        raise SpecSeedError([f"{path.name}: the document must be a mapping"])
    try:
        seed = PlatformSpecSeed.model_validate(document)
    except ValidationError as error:
        raise SpecSeedError(describe_validation_error(path.name, error)) from error
    if path.stem != seed.platform.value:
        raise SpecSeedError([f"{path.name}: the file name must be {seed.platform.value}{SEED_SUFFIX}"])
    return seed


def load_spec_directory(directory: Path) -> list[PlatformSpecSeed]:
    if not directory.is_dir():
        return []
    seeds: list[PlatformSpecSeed] = []
    problems: list[str] = []
    for path in sorted(directory.glob(f"*{SEED_SUFFIX}")):
        try:
            seeds.append(parse_spec_file(path))
        except SpecSeedError as error:
            problems.extend(error.problems)
    if problems:
        raise SpecSeedError(problems)
    return seeds
