from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.auth import AuthState
from tests.fakes.resources import FIXED_NOW

from motionile.core.resources import Resources
from motionile.modules.audit import ActorType, AuditContext, AuditEvent
from motionile.modules.auth import (
    EveryoneSignOut,
    InvalidOperatorError,
    ReasonTooLongError,
    SessionsRevokedEverywhere,
)
from motionile.modules.auth import everyone as everyone_module
from motionile.modules.auth.everyone import (
    SIGN_OUT_EVERYONE_ACTION,
    SIGN_OUT_EVERYONE_STARTED_ACTION,
    FamilyStore,
    LiveSessions,
    SignOutReport,
)
from motionile.modules.auth.service import AuthService
from motionile.scripts import sign_out_everyone

USER_A = UUID(int=1)
USER_B = UUID(int=2)
USER_C = UUID(int=3)


@dataclass
class Family:
    user_id: UUID
    family_id: UUID
    started_at: datetime
    revoked_at: datetime | None = None
    reason: str | None = None


@dataclass
class FakeFamilies:
    families: list[Family] = field(default_factory=list[Family])
    revoke_calls: list[list[UUID]] = field(default_factory=list[list[UUID]])

    def live(self, started_before: datetime) -> list[Family]:
        return [row for row in self.families if row.revoked_at is None and row.started_at <= started_before]

    async def live_family_totals(self, started_before: datetime) -> tuple[int, int]:
        rows = self.live(started_before)
        return len({row.user_id for row in rows}), len(rows)

    async def live_family_page(self, started_before: datetime, limit: int) -> list[tuple[UUID, UUID]]:
        rows = sorted(self.live(started_before), key=lambda row: row.family_id)[:limit]
        return [(row.user_id, row.family_id) for row in rows]

    async def revoke_families(self, family_ids: Sequence[UUID], reason: str, now: datetime) -> int:
        self.revoke_calls.append(list(family_ids))
        changed = 0
        for row in self.families:
            if row.family_id in family_ids and row.revoked_at is None:
                row.revoked_at, row.reason = now, reason
                changed += 1
        return changed


@dataclass
class Fixture:
    resources: Resources
    state: AuthState
    families: FakeFamilies
    published: list[SessionsRevokedEverywhere]

    def sign_out(self, batch_size: int = 2) -> EveryoneSignOut:
        def store(session: AsyncSession) -> FamilyStore:
            del session
            return self.families

        return EveryoneSignOut(self.resources, store, batch_size)

    async def denied(self, family_id: UUID) -> bool:
        store = self.resources.redis_store
        return await store.get(store.keys.key("auth.revoked", family_id)) is not None


async def fake_record(session: AsyncSession, event: AuditEvent, context: AuditContext | None = None) -> UUID:
    del context
    session.info["auth_state"].audit.append(event)
    return UUID(int=9)


@pytest.fixture
def fixture(auth_service: AuthService, auth_state: AuthState, monkeypatch: pytest.MonkeyPatch) -> Fixture:
    monkeypatch.setattr(everyone_module, "record", fake_record)
    published: list[SessionsRevokedEverywhere] = []

    async def remember(event: SessionsRevokedEverywhere) -> None:
        published.append(event)

    auth_service.resources.events.subscribe(SessionsRevokedEverywhere, remember, name="test.sessions_revoked")
    earlier = FIXED_NOW - timedelta(days=1)
    families = FakeFamilies(
        [
            Family(USER_A, UUID(int=101), earlier),
            Family(USER_A, UUID(int=102), earlier),
            Family(USER_B, UUID(int=103), earlier),
            Family(USER_C, UUID(int=104), FIXED_NOW + timedelta(seconds=1)),
            Family(USER_C, UUID(int=105), earlier, revoked_at=earlier, reason="logout"),
        ]
    )
    return Fixture(auth_service.resources, auth_state, families, published)


async def test_a_dry_count_sees_only_live_families_that_started_before_now(fixture: Fixture) -> None:
    assert await fixture.sign_out().live_sessions() == LiveSessions(users=2, families=3)
    assert fixture.families.revoke_calls == []


async def test_every_family_that_started_before_the_run_is_revoked_denied_and_reported(fixture: Fixture) -> None:
    report = await fixture.sign_out(batch_size=2).sign_out(
        revoke_integrations=True, reason="signing key leak", operator="oncall@motionile"
    )

    assert report == SignOutReport(users=2, families=3, integrations_revoked=True)
    assert fixture.families.revoke_calls == [[UUID(int=101), UUID(int=102)], [UUID(int=103)]]
    for family_id in (UUID(int=101), UUID(int=102), UUID(int=103)):
        assert await fixture.denied(family_id)
    assert not await fixture.denied(UUID(int=104))
    assert {row.reason for row in fixture.families.families if row.family_id.int in {101, 102, 103}} == {"admin"}
    assert next(row for row in fixture.families.families if row.family_id == UUID(int=104)).revoked_at is None


async def test_each_user_has_their_mcp_grants_and_api_keys_revoked_once(fixture: Fixture) -> None:
    await fixture.sign_out(batch_size=1).sign_out(revoke_integrations=True, reason="incident 42", operator="oncall")

    assert [(event.user_id, event.reason) for event in fixture.published] == [
        (USER_A, "signed_out_everyone"),
        (USER_B, "signed_out_everyone"),
    ]


async def test_integrations_can_be_kept(fixture: Fixture) -> None:
    report = await fixture.sign_out().sign_out(
        revoke_integrations=False, reason="session store reset", operator="oncall"
    )

    assert report.integrations_revoked is False
    assert fixture.published == []


async def test_a_started_row_before_any_revocation_and_a_counts_row_after_name_the_operator(
    fixture: Fixture,
) -> None:
    fixture.state.audit.clear()
    revoked_when_started: list[int] = []
    original = fixture.families.revoke_families

    async def counting(family_ids: Sequence[UUID], reason: str, now: datetime) -> int:
        revoked_when_started.append(len(fixture.state.audit))
        return await original(family_ids, reason, now)

    fixture.families.revoke_families = counting

    await fixture.sign_out().sign_out(revoke_integrations=True, reason="signing key leak", operator="oncall@motionile")

    started, finished = fixture.state.audit
    assert (started.action, started.actor_type, started.actor_user_id) == (
        SIGN_OUT_EVERYONE_STARTED_ACTION,
        ActorType.SYSTEM,
        None,
    )
    assert started.metadata == {
        "integrationsRevoked": True,
        "reason": "signing key leak",
        "operator": "oncall@motionile",
    }
    assert (finished.action, finished.actor_type) == (SIGN_OUT_EVERYONE_ACTION, ActorType.SYSTEM)
    assert finished.metadata == {
        "users": 2,
        "families": 3,
        "integrationsRevoked": True,
        "reason": "signing key leak",
        "operator": "oncall@motionile",
    }
    assert revoked_when_started == [1, 1]


async def test_a_second_run_finds_nothing_left_but_still_audits(fixture: Fixture) -> None:
    await fixture.sign_out().sign_out(revoke_integrations=True, reason="first", operator="oncall")
    fixture.state.audit.clear()

    report = await fixture.sign_out().sign_out(revoke_integrations=True, reason="second", operator="oncall")

    assert report == SignOutReport(users=0, families=0, integrations_revoked=True)
    assert [event.action for event in fixture.state.audit] == [
        SIGN_OUT_EVERYONE_STARTED_ACTION,
        SIGN_OUT_EVERYONE_ACTION,
    ]


async def test_an_overlong_reason_is_refused_before_anything_is_revoked(fixture: Fixture) -> None:
    with pytest.raises(ReasonTooLongError):
        await fixture.sign_out().sign_out(revoke_integrations=True, reason="x" * 201, operator="oncall")

    assert fixture.families.revoke_calls == []


@pytest.mark.parametrize("operator", ["", "two words", "x" * 101, "-leading", "semi;colon"])
async def test_an_operator_that_is_not_a_plain_handle_is_refused_before_anything_is_audited_or_revoked(
    fixture: Fixture, operator: str
) -> None:
    fixture.state.audit.clear()

    with pytest.raises(InvalidOperatorError):
        await fixture.sign_out().sign_out(revoke_integrations=True, reason="drill", operator=operator)

    assert fixture.families.revoke_calls == []
    assert fixture.state.audit == []


def test_the_script_never_revokes_without_the_confirmation_flag() -> None:
    request = sign_out_everyone.request_from(["--reason", "drill", "--operator", "oncall"])

    assert request.confirmed is False
    assert (request.reason, request.operator) == ("drill", "oncall")
    assert sign_out_everyone.request_from([sign_out_everyone.CONFIRMATION_FLAG]).confirmed is True
    assert sign_out_everyone.request_from([sign_out_everyone.CONFIRMATION_FLAG, "--operator", " "]).operator is None
