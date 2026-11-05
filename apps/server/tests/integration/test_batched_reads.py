from collections.abc import Generator
from contextlib import contextmanager
from typing import Any
from uuid import UUID

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.ids import new_id
from motionile.modules.access import Permission, Role, RolePermission, UserRole
from motionile.modules.access.repository import AccessRepository
from motionile.modules.catalog.models import Category, Topic
from motionile.modules.catalog.repository import CatalogRepository
from motionile.modules.users import User, UserContact
from motionile.modules.users.repository import UsersRepository


@contextmanager
def counted_statements(session: AsyncSession) -> Generator[list[str]]:
    statements: list[str] = []
    engine = session.get_bind()

    def record(_conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", record)


def selects(statements: list[str]) -> list[str]:
    return [statement for statement in statements if statement.lstrip().upper().startswith("SELECT")]


async def add_user(session: AsyncSession, label: str, *contacts: tuple[str, bool]) -> UUID:
    user_id = new_id()
    session.add(User(id=user_id, name=label, status="active"))
    await session.flush()
    for value, primary in contacts:
        session.add(UserContact(id=new_id(), user_id=user_id, kind="email", value=value, is_primary=primary))
    await session.flush()
    return user_id


async def add_role(session: AsyncSession, key: str, permission_keys: list[str]) -> UUID:
    role = Role(id=new_id(), key=key, name=key, is_system=False)
    session.add(role)
    await session.flush()
    for permission_key in permission_keys:
        permission = Permission(id=new_id(), key=permission_key)
        session.add(permission)
        await session.flush()
        session.add(RolePermission(role_id=role.id, permission_id=permission.id))
    await session.flush()
    return role.id


async def test_role_permissions_and_member_counts_load_in_one_query_each(rolled_back_session: AsyncSession) -> None:
    session = rolled_back_session
    editors = await add_role(session, "perf_editors", ["perf.write", "perf.read"])
    viewers = await add_role(session, "perf_viewers", [])
    first = await add_user(session, "First")
    second = await add_user(session, "Second")
    session.add_all([UserRole(user_id=first, role_id=editors), UserRole(user_id=second, role_id=editors)])
    await session.flush()
    repository = AccessRepository(session)

    with counted_statements(session) as statements:
        permissions = await repository.permission_keys_by_role([editors, viewers])
        counts = await repository.user_counts_by_role([editors, viewers])

    assert permissions == {editors: ["perf.read", "perf.write"], viewers: []}
    assert counts == {editors: 2, viewers: 0}
    assert len(selects(statements)) == 2


async def test_batched_role_reads_skip_the_database_for_no_roles(rolled_back_session: AsyncSession) -> None:
    repository = AccessRepository(rolled_back_session)

    with counted_statements(rolled_back_session) as statements:
        assert await repository.permission_keys_by_role([]) == {}
        assert await repository.user_counts_by_role([]) == {}

    assert statements == []


async def test_admin_user_summaries_read_contacts_and_roles_in_one_query_each(
    rolled_back_session: AsyncSession,
) -> None:
    session = rolled_back_session
    role = await add_role(session, "perf_members", [])
    with_primary = await add_user(
        session, "Primary", ("secondary-perf@example.com", False), ("primary-perf@example.com", True)
    )
    without_primary = await add_user(session, "Unverified", ("other-perf@example.com", False))
    session.add(UserRole(user_id=with_primary, role_id=role))
    await session.flush()
    repository = UsersRepository(session)

    with counted_statements(session) as statements:
        contacts = await repository.primary_contacts_by_user([with_primary, without_primary])
        roles = await repository.roles_by_user([with_primary, without_primary])

    assert contacts == {with_primary: "primary-perf@example.com"}
    assert roles == {with_primary: ["perf_members"], without_primary: []}
    assert len(selects(statements)) == 2


async def test_catalog_paths_load_every_subcategory_topic_in_one_query(rolled_back_session: AsyncSession) -> None:
    session = rolled_back_session
    category = Category(id=new_id(), level="category", slug="perf-category", name="Perf category", is_active=True)
    session.add(category)
    await session.flush()
    subcategories = [
        Category(
            id=new_id(),
            parent_id=category.id,
            level="subcategory",
            slug=f"perf-sub-{index}",
            name=f"Perf sub {index}",
            sort_order=index,
            is_active=True,
        )
        for index in range(3)
    ]
    session.add_all(subcategories)
    await session.flush()
    session.add_all(
        Topic(
            id=new_id(),
            category_id=subcategory.id,
            slug=f"perf-topic-{index}",
            title=f"Perf topic {index}",
            sort_order=index,
            is_active=index != 1,
        )
        for subcategory in subcategories
        for index in range(2, -1, -1)
    )
    await session.flush()

    with counted_statements(session) as statements:
        rows = await CatalogRepository(session).paths()

    assert len(selects(statements)) == 2
    mine = [
        (subcategory.slug if subcategory else None, topic.slug if topic else None)
        for parent, subcategory, topic in rows
        if parent.id == category.id
    ]
    assert mine == [
        (None, None),
        *[
            entry
            for index in range(3)
            for entry in [
                (f"perf-sub-{index}", None),
                (f"perf-sub-{index}", "perf-topic-0"),
                (f"perf-sub-{index}", "perf-topic-2"),
            ]
        ],
    ]
