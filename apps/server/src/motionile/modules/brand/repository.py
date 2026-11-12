from collections.abc import Callable, Collection, Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from typing import Any, Final, Protocol
from uuid import UUID

from sqlalchemy import case, delete, false, func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.ids import new_id
from motionile.core.pagination import Cursor, keyset_page
from motionile.modules.brand.models import BrandFont, BrandProfile

QUOTA_LOCK_NAMESPACE: Final = "brand.profiles"
FRESH_ROWS: Final = {"populate_existing": True}
FONT_SEED_COLUMNS: Final = (
    "family",
    "category",
    "scripts",
    "weights",
    "is_variable",
    "license_name",
    "license_url",
    "upstream_url",
    "source_package",
    "source_version",
    "reserved_font_name",
)

type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type ProfileStoreFactory = Callable[[AsyncSession], "BrandProfileStore"]
type FontStoreFactory = Callable[[AsyncSession], "BrandFontStore"]


@dataclass(frozen=True, slots=True)
class NewBrandProfile:
    user_id: UUID
    name: str
    is_default: bool
    values: Mapping[str, Any] = field(default_factory=dict[str, Any])


@dataclass(frozen=True, slots=True)
class FontSeedRow:
    key: str
    family: str
    category: str
    scripts: list[str]
    weights: list[int]
    is_variable: bool
    license_name: str
    license_url: str
    upstream_url: str
    source_package: str
    source_version: str
    reserved_font_name: str | None
    sort_order: int
    is_enabled: bool


class BrandProfileStore(Protocol):
    async def page(self, user_id: UUID, cursor: Cursor | None, limit: int) -> list[BrandProfile]: ...

    async def get(self, user_id: UUID, profile_id: UUID, *, for_update: bool = False) -> BrandProfile | None: ...

    async def default_of(self, user_id: UUID) -> BrandProfile | None: ...

    async def all_of(self, user_id: UUID) -> list[BrandProfile]: ...

    async def count(self, user_id: UUID) -> int: ...

    async def lock_quota(self, user_id: UUID) -> None: ...

    async def name_taken(self, user_id: UUID, name: str, except_id: UUID | None) -> bool: ...

    async def insert(self, row: NewBrandProfile) -> BrandProfile: ...

    async def save(self, profile: BrandProfile) -> None: ...

    async def clear_default(self, user_id: UUID, except_id: UUID | None) -> None: ...

    async def delete(self, user_id: UUID, profile_id: UUID) -> bool: ...

    async def using_font(self, key: str) -> int: ...


class BrandFontStore(Protocol):
    async def listed(self, *, enabled_only: bool) -> list[BrandFont]: ...

    async def get(self, key: str) -> BrandFont | None: ...

    async def get_many(self, keys: Collection[str]) -> dict[str, BrandFont]: ...

    async def update(self, key: str, values: Mapping[str, Any]) -> BrandFont | None: ...

    async def upsert(self, row: FontSeedRow) -> bool: ...


class SqlBrandProfileRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def page(self, user_id: UUID, cursor: Cursor | None, limit: int) -> list[BrandProfile]:
        statement = select(BrandProfile).where(BrandProfile.user_id == user_id)
        paged = keyset_page(
            statement, created_at=BrandProfile.created_at, id_=BrandProfile.id, cursor=cursor, limit=limit
        )
        return list(await self.session.scalars(paged.execution_options(**FRESH_ROWS)))

    async def get(self, user_id: UUID, profile_id: UUID, *, for_update: bool = False) -> BrandProfile | None:
        statement = select(BrandProfile).where(BrandProfile.id == profile_id, BrandProfile.user_id == user_id)
        if for_update:
            statement = statement.with_for_update()
        return await self.session.scalar(statement.execution_options(**FRESH_ROWS))

    async def default_of(self, user_id: UUID) -> BrandProfile | None:
        statement = select(BrandProfile).where(BrandProfile.user_id == user_id, BrandProfile.is_default.is_(True))
        return await self.session.scalar(statement.execution_options(**FRESH_ROWS))

    async def all_of(self, user_id: UUID) -> list[BrandProfile]:
        statement = (
            select(BrandProfile)
            .where(BrandProfile.user_id == user_id)
            .order_by(BrandProfile.created_at, BrandProfile.id)
            .execution_options(**FRESH_ROWS)
        )
        return list(await self.session.scalars(statement))

    async def count(self, user_id: UUID) -> int:
        statement = select(func.count()).select_from(BrandProfile).where(BrandProfile.user_id == user_id)
        return int(await self.session.scalar(statement) or 0)

    async def lock_quota(self, user_id: UUID) -> None:
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:name, 0))"),
            {"name": f"{QUOTA_LOCK_NAMESPACE}:{user_id}"},
        )

    async def name_taken(self, user_id: UUID, name: str, except_id: UUID | None) -> bool:
        statement = select(BrandProfile.id).where(
            BrandProfile.user_id == user_id, func.lower(BrandProfile.name) == name.lower()
        )
        if except_id is not None:
            statement = statement.where(BrandProfile.id != except_id)
        return await self.session.scalar(statement.limit(1)) is not None

    async def insert(self, row: NewBrandProfile) -> BrandProfile:
        profile = BrandProfile(id=new_id(), user_id=row.user_id, name=row.name, is_default=row.is_default, **row.values)
        self.session.add(profile)
        await self.session.flush()
        await self.session.refresh(profile)
        return profile

    async def save(self, profile: BrandProfile) -> None:
        await self.session.flush()
        await self.session.refresh(profile)

    async def clear_default(self, user_id: UUID, except_id: UUID | None) -> None:
        statement = (
            update(BrandProfile)
            .where(BrandProfile.user_id == user_id, BrandProfile.is_default.is_(True))
            .values(is_default=False)
        )
        if except_id is not None:
            statement = statement.where(BrandProfile.id != except_id)
        await self.session.execute(statement.execution_options(synchronize_session=False))
        await self.session.flush()

    async def delete(self, user_id: UUID, profile_id: UUID) -> bool:
        statement = (
            delete(BrandProfile)
            .where(BrandProfile.id == profile_id, BrandProfile.user_id == user_id)
            .returning(BrandProfile.id)
        )
        return await self.session.scalar(statement) is not None

    async def using_font(self, key: str) -> int:
        statement = (
            select(func.count())
            .select_from(BrandProfile)
            .where((BrandProfile.heading_font == key) | (BrandProfile.body_font == key))
        )
        return int(await self.session.scalar(statement) or 0)


class SqlBrandFontRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def listed(self, *, enabled_only: bool) -> list[BrandFont]:
        statement = select(BrandFont).order_by(BrandFont.sort_order, BrandFont.key)
        if enabled_only:
            statement = statement.where(BrandFont.is_enabled.is_(True))
        return list(await self.session.scalars(statement.execution_options(**FRESH_ROWS)))

    async def get(self, key: str) -> BrandFont | None:
        statement = select(BrandFont).where(BrandFont.key == key).execution_options(**FRESH_ROWS)
        return await self.session.scalar(statement)

    async def get_many(self, keys: Collection[str]) -> dict[str, BrandFont]:
        if not keys:
            return {}
        statement = select(BrandFont).where(BrandFont.key.in_(list(keys))).execution_options(**FRESH_ROWS)
        return {font.key: font for font in await self.session.scalars(statement)}

    async def update(self, key: str, values: Mapping[str, Any]) -> BrandFont | None:
        statement = (
            update(BrandFont)
            .where(BrandFont.key == key)
            .values(**values, updated_at=func.now())
            .returning(BrandFont)
            .execution_options(**FRESH_ROWS)
        )
        return await self.session.scalar(statement)

    async def upsert(self, row: FontSeedRow) -> bool:
        values = {
            "key": row.key,
            "family": row.family,
            "category": row.category,
            "scripts": row.scripts,
            "weights": row.weights,
            "is_variable": row.is_variable,
            "license_name": row.license_name,
            "license_url": row.license_url,
            "upstream_url": row.upstream_url,
            "source_package": row.source_package,
            "source_version": row.source_version,
            "reserved_font_name": row.reserved_font_name,
            "sort_order": row.sort_order,
            "is_enabled": row.is_enabled,
        }
        statement = pg_insert(BrandFont).values(**values)
        excluded = statement.excluded
        statement = statement.on_conflict_do_update(
            index_elements=[BrandFont.key],
            set_={
                **{column: excluded[column] for column in FONT_SEED_COLUMNS},
                "is_enabled": case((excluded.reserved_font_name.is_(None), BrandFont.is_enabled), else_=false()),
                "updated_at": func.now(),
            },
        ).returning(text("xmax = 0"))
        return bool(await self.session.scalar(statement))
