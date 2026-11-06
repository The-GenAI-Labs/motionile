from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.ids import new_id
from motionile.modules.brand import SqlBrandFontRepository, manifest_path, parse_manifest, seed_rows
from motionile.modules.brand.repository import NewBrandProfile, SqlBrandProfileRepository
from motionile.modules.brand.schemas import DEFAULT_CAPTION_STYLE, DEFAULT_PALETTE


async def make_user(session: AsyncSession) -> UUID:
    user_id = new_id()
    await session.execute(text("INSERT INTO users (id) VALUES (:id)"), {"id": user_id})
    return user_id


async def seed_fonts(session: AsyncSession) -> None:
    fonts = SqlBrandFontRepository(session)
    for row in seed_rows(parse_manifest(manifest_path().read_text(encoding="utf-8"))):
        await fonts.upsert(row)


async def default_id(store: SqlBrandProfileRepository, user_id: UUID) -> UUID | None:
    profile = await store.default_of(user_id)
    return profile.id if profile is not None else None


def values(**overrides: object) -> dict[str, object]:
    return {
        "palette": DEFAULT_PALETTE.model_dump(mode="json"),
        "heading_font": "inter",
        "body_font": "inter",
        "caption_style": DEFAULT_CAPTION_STYLE.model_dump(mode="json"),
        **overrides,
    }


async def test_the_font_seed_is_idempotent_and_keeps_admin_curation(rolled_back_session: AsyncSession) -> None:
    rows = seed_rows(parse_manifest(manifest_path().read_text(encoding="utf-8")))
    fonts = SqlBrandFontRepository(rolled_back_session)
    for row in rows:
        await fonts.upsert(row)
    await fonts.update("oswald", {"is_enabled": False, "sort_order": 999})
    second = [await fonts.upsert(row) for row in rows]
    assert not any(second)
    oswald = await fonts.get("oswald")
    assert oswald is not None
    assert (oswald.is_enabled, oswald.sort_order) == (False, 999)
    listed = await fonts.listed(enabled_only=True)
    assert "oswald" not in {font.key for font in listed}
    assert len(await fonts.get_many(["inter", "poppins", "missing"])) == 2


async def test_profiles_are_owner_scoped_and_one_default_per_user(rolled_back_session: AsyncSession) -> None:
    await seed_fonts(rolled_back_session)
    owner, stranger = await make_user(rolled_back_session), await make_user(rolled_back_session)
    store = SqlBrandProfileRepository(rolled_back_session)
    first = await store.insert(NewBrandProfile(owner, "Acme", True, values()))
    second = await store.insert(NewBrandProfile(owner, "Beta", False, values(heading_font="poppins")))
    assert await store.get(stranger, first.id) is None
    assert await store.get(owner, first.id, for_update=True) is not None
    assert await store.count(owner) == 2
    assert await default_id(store, owner) == first.id
    assert await store.name_taken(owner, "acme", None)
    assert not await store.name_taken(owner, "acme", first.id)
    assert await store.using_font("poppins") >= 1
    await store.clear_default(owner, second.id)
    second.is_default = True
    await store.save(second)
    assert await default_id(store, owner) == second.id
    page = await store.page(owner, None, 1)
    assert [profile.id for profile in page] == [second.id, first.id]
    assert not await store.delete(stranger, first.id)
    assert await store.delete(owner, first.id)


async def test_the_database_refuses_a_second_default_and_unknown_fonts(rolled_back_session: AsyncSession) -> None:
    await seed_fonts(rolled_back_session)
    owner = await make_user(rolled_back_session)
    store = SqlBrandProfileRepository(rolled_back_session)
    await store.insert(NewBrandProfile(owner, "Acme", True, values()))
    async with rolled_back_session.begin_nested():
        with pytest.raises(IntegrityError):
            await store.insert(NewBrandProfile(owner, "Beta", True, values()))
    async with rolled_back_session.begin_nested():
        with pytest.raises(IntegrityError):
            await store.insert(NewBrandProfile(owner, "Gamma", False, values(body_font="comic-sans")))
