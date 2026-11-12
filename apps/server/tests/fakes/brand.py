from collections.abc import AsyncGenerator, Collection, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.media import World

from motionile.core.ids import new_id
from motionile.core.pagination import Cursor
from motionile.engine.safety import Decision, ImageSubject, SafetyVerdict, TextSubject
from motionile.modules.brand.models import BrandFont, BrandProfile
from motionile.modules.brand.repository import FontSeedRow, NewBrandProfile
from motionile.modules.brand.runtime import BrandLimits

EPOCH = datetime(2026, 11, 6, 9, 0, tzinfo=UTC)
TICK = timedelta(seconds=1)
DEFAULT_BRAND_LIMITS = BrandLimits(
    max_profiles_per_user=3, max_pronunciations=20, max_banned_words=20, logo_max_bytes=2 * 1024 * 1024
)
PROFILE_DEFAULTS: dict[str, Any] = {
    "niche": None,
    "audience": None,
    "tone_preset": "friendly",
    "tone_notes": None,
    "language": "en",
    "logo_asset_id": None,
    "logo_variants": {},
    "intro": {},
    "watermark": {},
    "caption_style": {},
    "end_card": {},
    "default_hashtags": [],
    "banned_words": [],
    "pronunciations": [],
    "pronunciation_sync": {},
}


@dataclass
class StaticBrandRuntime:
    value: BrandLimits = DEFAULT_BRAND_LIMITS

    async def limits(self, session: AsyncSession) -> BrandLimits:
        del session
        return self.value


def allow() -> SafetyVerdict:
    return SafetyVerdict(Decision.ALLOW, None, None)


@dataclass
class FakeBrandSafety:
    text_verdict: SafetyVerdict = field(default_factory=allow)
    upload_verdicts: list[SafetyVerdict] = field(default_factory=list[SafetyVerdict])
    texts: list[TextSubject] = field(default_factory=list[TextSubject])
    uploads: list[tuple[ImageSubject, str, bool, int]] = field(
        default_factory=list[tuple[ImageSubject, str, bool, int]]
    )

    def bind(self, session: AsyncSession) -> "FakeBrandSafety":
        del session
        return self

    async def check_texts(self, subjects: Sequence[TextSubject]) -> list[SafetyVerdict]:
        self.texts.extend(subjects)
        return [self.text_verdict for _ in subjects]

    async def screen_upload(
        self, subject: ImageSubject, data: bytes, media_type: str, *, is_image: bool
    ) -> SafetyVerdict:
        self.uploads.append((subject, media_type, is_image, len(data)))
        return self.upload_verdicts.pop(0) if self.upload_verdicts else allow()


def font_row(key: str, family: str, *, enabled: bool = True, scripts: Sequence[str] = ("latin",)) -> BrandFont:
    return BrandFont(
        key=key,
        family=family,
        category="sans",
        scripts=list(scripts),
        weights=[400, 700],
        is_variable=True,
        license_name="SIL Open Font License 1.1",
        license_url="https://openfontlicense.org",
        upstream_url=f"https://github.com/example/{key}",
        source_package=f"@fontsource-variable/{key}",
        source_version="5.3.0",
        reserved_font_name=None,
        is_enabled=enabled,
        sort_order=0,
        created_at=EPOCH,
        updated_at=EPOCH,
    )


@dataclass
class BrandWorld:
    media: World = field(default_factory=World)
    profiles: dict[UUID, BrandProfile] = field(default_factory=dict[UUID, BrandProfile])
    fonts: dict[str, BrandFont] = field(default_factory=dict[str, BrandFont])
    locks: list[str] = field(default_factory=list[str])
    tick: int = 0

    def __post_init__(self) -> None:
        for key, family in (("inter", "Inter"), ("poppins", "Poppins"), ("geist", "Geist")):
            self.fonts[key] = font_row(key, family)

    @asynccontextmanager
    async def transaction(self) -> AsyncGenerator[AsyncSession]:
        snapshot = {profile_id: dict(vars(profile)) for profile_id, profile in self.profiles.items()}
        existing = dict(self.profiles)
        async with self.media.transaction() as session:
            try:
                yield session
            except BaseException:
                self.profiles = existing
                for profile_id, state in snapshot.items():
                    profile = self.profiles[profile_id]
                    for name, value in state.items():
                        if not name.startswith("_"):
                            setattr(profile, name, value)
                raise

    def profile_store(self, session: AsyncSession) -> "InMemoryBrandProfileStore":
        del session
        return InMemoryBrandProfileStore(self)

    def font_store(self, session: AsyncSession) -> "InMemoryBrandFontStore":
        del session
        return InMemoryBrandFontStore(self)

    def stamp(self) -> datetime:
        self.tick += 1
        return EPOCH + TICK * self.tick

    def of(self, user_id: UUID) -> list[BrandProfile]:
        return sorted(
            (profile for profile in self.profiles.values() if profile.user_id == user_id),
            key=lambda profile: (profile.created_at, profile.id),
        )


class InMemoryBrandProfileStore:
    def __init__(self, world: BrandWorld) -> None:
        self._world = world

    async def page(self, user_id: UUID, cursor: Cursor | None, limit: int) -> list[BrandProfile]:
        rows = sorted(self._world.of(user_id), key=lambda profile: (profile.created_at, profile.id), reverse=True)
        if cursor is not None:
            rows = [row for row in rows if (row.created_at, row.id) < (cursor.created_at, cursor.id)]
        return rows[: limit + 1]

    async def get(self, user_id: UUID, profile_id: UUID, *, for_update: bool = False) -> BrandProfile | None:
        if for_update:
            self._world.locks.append(f"row:{profile_id}")
        profile = self._world.profiles.get(profile_id)
        return profile if profile is not None and profile.user_id == user_id else None

    async def default_of(self, user_id: UUID) -> BrandProfile | None:
        return next((profile for profile in self._world.of(user_id) if profile.is_default), None)

    async def all_of(self, user_id: UUID) -> list[BrandProfile]:
        return self._world.of(user_id)

    async def count(self, user_id: UUID) -> int:
        return len(self._world.of(user_id))

    async def lock_quota(self, user_id: UUID) -> None:
        self._world.locks.append(f"quota:{user_id}")

    async def name_taken(self, user_id: UUID, name: str, except_id: UUID | None) -> bool:
        return any(
            profile.name.lower() == name.lower() and profile.id != except_id for profile in self._world.of(user_id)
        )

    async def insert(self, row: NewBrandProfile) -> BrandProfile:
        at = self._world.stamp()
        values = {**PROFILE_DEFAULTS, **row.values}
        profile = BrandProfile(
            id=new_id(),
            user_id=row.user_id,
            name=row.name,
            is_default=row.is_default,
            created_at=at,
            updated_at=at,
            **values,
        )
        self._world.profiles[profile.id] = profile
        return profile

    async def save(self, profile: BrandProfile) -> None:
        profile.updated_at = self._world.stamp()

    async def clear_default(self, user_id: UUID, except_id: UUID | None) -> None:
        for profile in self._world.of(user_id):
            if profile.id != except_id:
                profile.is_default = False

    async def delete(self, user_id: UUID, profile_id: UUID) -> bool:
        profile = self._world.profiles.get(profile_id)
        if profile is None or profile.user_id != user_id:
            return False
        del self._world.profiles[profile_id]
        return True

    async def using_font(self, key: str) -> int:
        return sum(1 for profile in self._world.profiles.values() if key in {profile.heading_font, profile.body_font})


class InMemoryBrandFontStore:
    def __init__(self, world: BrandWorld) -> None:
        self._world = world

    async def listed(self, *, enabled_only: bool) -> list[BrandFont]:
        fonts = sorted(self._world.fonts.values(), key=lambda font: (font.sort_order, font.key))
        return [font for font in fonts if font.is_enabled or not enabled_only]

    async def get(self, key: str) -> BrandFont | None:
        return self._world.fonts.get(key)

    async def get_many(self, keys: Collection[str]) -> dict[str, BrandFont]:
        return {key: self._world.fonts[key] for key in keys if key in self._world.fonts}

    async def update(self, key: str, values: Mapping[str, Any]) -> BrandFont | None:
        font = self._world.fonts.get(key)
        if font is None:
            return None
        for name, value in values.items():
            setattr(font, name, value)
        font.updated_at = self._world.stamp()
        return font

    async def upsert(self, row: FontSeedRow) -> bool:
        existing = self._world.fonts.get(row.key)
        if existing is None:
            self._world.fonts[row.key] = font_row(row.key, row.family, enabled=row.is_enabled)
            return True
        existing.family = row.family
        if row.reserved_font_name is not None:
            existing.is_enabled = False
        return False
