from datetime import timedelta
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.unit.modules.integrations.support import USER, Harness, build_harness

from motionile.modules.integrations.domain import IntegrationPrincipal
from motionile.modules.integrations.exceptions import DailyLimitExceededError, InvalidTokenError
from motionile.modules.integrations.hooks import PublicationTargetUsage
from motionile.modules.integrations.schemas import ApiKeyCreateRequest
from motionile.modules.publishing import TargetSpendChange

JOB_A = UUID(int=101)
JOB_B = UUID(int=102)
JOB_C = UUID(int=103)


@pytest.fixture
def harness() -> Harness:
    built = build_harness()
    built.add_user()
    return built


async def grant_principal(harness: Harness) -> IntegrationPrincipal:
    response = await harness.tokens(harness.add_client())
    return await harness.service.authenticate_bearer(response.access_token)


async def reserve(harness: Harness, principal: IntegrationPrincipal, reference: UUID, amount: int) -> None:
    async with AsyncSession() as session:
        await harness.service.reserve_spend(
            session, principal, tool="create_video", reference_type="job", reference_id=reference, credits=amount
        )


async def settle(harness: Harness, reference: UUID, *, charged: int | None, released: bool) -> None:
    async with AsyncSession() as session:
        await harness.service.settle_spend(
            session, reference_type="job", reference_id=reference, charged=charged, released=released
        )


async def test_reserved_and_committed_spend_count_and_released_does_not(harness: Harness) -> None:
    principal = await grant_principal(harness)
    assert await harness.service.remaining_daily_credits(principal) == 300
    await reserve(harness, principal, JOB_A, 120)
    await reserve(harness, principal, JOB_B, 100)
    assert await harness.service.remaining_daily_credits(principal) == 80
    await settle(harness, JOB_A, charged=90, released=False)
    assert await harness.service.remaining_daily_credits(principal) == 110
    await settle(harness, JOB_B, charged=None, released=True)
    assert await harness.service.remaining_daily_credits(principal) == 210
    usage = harness.world.usage
    assert usage[("job", JOB_A)].status == "committed"
    assert usage[("job", JOB_A)].charged == 90
    assert usage[("job", JOB_B)].status == "released"


async def test_exceeding_the_limit_raises_with_the_remaining_amount_and_writes_nothing(harness: Harness) -> None:
    principal = await grant_principal(harness)
    await reserve(harness, principal, JOB_A, 250)
    with pytest.raises(DailyLimitExceededError) as raised:
        await reserve(harness, principal, JOB_B, 51)
    assert raised.value.remaining == 50
    assert raised.value.extensions == {"remaining": 50}
    assert ("job", JOB_B) not in harness.world.usage
    await reserve(harness, principal, JOB_B, 50)
    assert await harness.service.remaining_daily_credits(principal) == 0


async def test_the_window_is_a_rolling_twenty_four_hours(harness: Harness) -> None:
    principal = await grant_principal(harness)
    await reserve(harness, principal, JOB_A, 300)
    harness.clock.advance(timedelta(hours=23))
    assert await harness.service.remaining_daily_credits(principal) == 0
    harness.clock.advance(timedelta(hours=1, seconds=1))
    assert await harness.service.remaining_daily_credits(principal) == 300


async def test_rereserving_the_same_reference_replaces_its_amount(harness: Harness) -> None:
    principal = await grant_principal(harness)
    await reserve(harness, principal, JOB_A, 200)
    await reserve(harness, principal, JOB_A, 250)
    assert await harness.service.remaining_daily_credits(principal) == 50


async def test_settlement_is_conditional_and_clamped(harness: Harness) -> None:
    principal = await grant_principal(harness)
    await reserve(harness, principal, JOB_A, 40)
    await settle(harness, JOB_A, charged=1000, released=False)
    assert harness.world.usage[("job", JOB_A)].charged == 40
    await settle(harness, JOB_A, charged=None, released=True)
    assert harness.world.usage[("job", JOB_A)].status == "committed"
    await settle(harness, JOB_C, charged=5, released=False)
    assert ("job", JOB_C) not in harness.world.usage


async def test_lowering_the_daily_limit_applies_to_the_next_reservation(harness: Harness) -> None:
    principal = await grant_principal(harness)
    (grant,) = harness.world.grants.values()
    await reserve(harness, principal, JOB_A, 100)
    grant.daily_credit_limit = 120
    with pytest.raises(DailyLimitExceededError) as raised:
        await reserve(harness, principal, JOB_B, 30)
    assert raised.value.remaining == 20


async def test_api_keys_use_their_own_or_the_default_limit(harness: Harness) -> None:
    created = await harness.create_api_key(
        USER, ApiKeyCreateRequest.model_validate({"name": "ci", "scopes": ["videos:create"], "dailyCreditLimit": 10})
    )
    principal = await harness.service.authenticate_bearer(created.key)
    assert await harness.service.remaining_daily_credits(principal) == 10
    with pytest.raises(DailyLimitExceededError):
        await reserve(harness, principal, JOB_A, 11)
    default = await harness.create_api_key(
        USER, ApiKeyCreateRequest.model_validate({"name": "default", "scopes": ["videos:create"]})
    )
    assert await harness.service.remaining_daily_credits(await harness.service.authenticate_bearer(default.key)) == 200


async def test_revoked_principals_cannot_reserve(harness: Harness) -> None:
    principal = await grant_principal(harness)
    assert principal.grant_id is not None
    await harness.service.revoke_grant(USER, principal.grant_id)
    with pytest.raises(InvalidTokenError):
        await reserve(harness, principal, JOB_A, 1)


@pytest.mark.parametrize(
    ("tool", "reference_type", "amount"),
    [("Create Video", "job", 1), ("create_video", "render", 1), ("create_video", "job", -1)],
)
async def test_reservations_are_validated(harness: Harness, tool: str, reference_type: str, amount: int) -> None:
    principal = await grant_principal(harness)
    async with AsyncSession() as session:
        with pytest.raises(ValueError, match="invalid spend reservation"):
            await harness.service.reserve_spend(
                session, principal, tool=tool, reference_type=reference_type, reference_id=JOB_A, credits=amount
            )


PUBLICATION = UUID(int=201)
TARGET = UUID(int=202)


async def publish_reservation(harness: Harness, principal: IntegrationPrincipal, amount: int) -> None:
    async with AsyncSession() as session:
        await harness.service.reserve_spend(
            session, principal, tool="publish", reference_type="publication", reference_id=PUBLICATION, credits=amount
        )


def target_usage(harness: Harness) -> PublicationTargetUsage:
    return PublicationTargetUsage(harness.world.store)


async def changed(harness: Harness, *, before: int, after: int, held: bool) -> None:
    change = TargetSpendChange(target_id=TARGET, before=before, after=after, held=held, at=harness.clock.now())
    async with AsyncSession() as session:
        await target_usage(harness).changed(session, PUBLICATION, change)


async def retry(harness: Harness, amount: int, *, before: int = 0) -> None:
    await changed(harness, before=before, after=amount, held=True)


async def settle_publication(harness: Harness, charged: int) -> None:
    async with AsyncSession() as session:
        await harness.service.settle_spend(
            session, reference_type="publication", reference_id=PUBLICATION, charged=charged, released=charged == 0
        )


async def settle_targets(harness: Harness, charges: dict[UUID, int]) -> None:
    async with AsyncSession() as session:
        await target_usage(harness).settled(session, PUBLICATION, charges)


async def test_a_retry_after_the_first_settlement_counts_against_the_limit_again(harness: Harness) -> None:
    principal = await grant_principal(harness)
    await publish_reservation(harness, principal, 50)
    async with AsyncSession() as session:
        await harness.service.settle_spend(
            session, reference_type="publication", reference_id=PUBLICATION, charged=20, released=False
        )
    assert await harness.service.remaining_daily_credits(principal) == 280

    await retry(harness, 30)

    assert await harness.service.remaining_daily_credits(principal) == 250
    row = harness.world.usage[("publication_target", TARGET)]
    assert (row.status, row.credits, row.mcp_grant_id, row.tool) == ("reserved", 30, principal.grant_id, "publish")
    await settle_targets(harness, {TARGET: 30})
    assert harness.world.usage[("publication_target", TARGET)].status == "committed"
    assert await harness.service.remaining_daily_credits(principal) == 250


async def test_a_retry_that_fails_again_releases_its_count(harness: Harness) -> None:
    principal = await grant_principal(harness)
    await publish_reservation(harness, principal, 50)
    async with AsyncSession() as session:
        await harness.service.settle_spend(
            session, reference_type="publication", reference_id=PUBLICATION, charged=0, released=True
        )
    await retry(harness, 30)
    await settle_targets(harness, {TARGET: 0})

    assert harness.world.usage[("publication_target", TARGET)].status == "released"
    assert await harness.service.remaining_daily_credits(principal) == 300
    await retry(harness, 30)
    assert await harness.service.remaining_daily_credits(principal) == 270


async def test_a_retry_before_the_first_settlement_is_covered_by_the_publication_reservation(
    harness: Harness,
) -> None:
    principal = await grant_principal(harness)
    await publish_reservation(harness, principal, 50)

    await retry(harness, 30)

    assert ("publication_target", TARGET) not in harness.world.usage
    assert await harness.service.remaining_daily_credits(principal) == 250


async def test_a_retry_of_a_publication_made_in_the_web_app_counts_nowhere(harness: Harness) -> None:
    await retry(harness, 30)

    assert harness.world.usage == {}


UNKNOWN_HELD = 30
PUBLISHED_CHARGE = 20


async def settled_with_an_unknown_target(harness: Harness) -> IntegrationPrincipal:
    principal = await grant_principal(harness)
    await publish_reservation(harness, principal, PUBLISHED_CHARGE + UNKNOWN_HELD)
    await settle_publication(harness, PUBLISHED_CHARGE + UNKNOWN_HELD)
    assert await harness.service.remaining_daily_credits(principal) == 300 - PUBLISHED_CHARGE - UNKNOWN_HELD
    return principal


async def test_retrying_an_unknown_target_moves_its_hold_out_of_the_publication_instead_of_counting_it_twice(
    harness: Harness,
) -> None:
    principal = await settled_with_an_unknown_target(harness)

    await retry(harness, UNKNOWN_HELD, before=UNKNOWN_HELD)

    assert harness.world.usage[("publication", PUBLICATION)].charged == PUBLISHED_CHARGE
    assert await harness.service.remaining_daily_credits(principal) == 300 - PUBLISHED_CHARGE - UNKNOWN_HELD
    await settle_targets(harness, {TARGET: UNKNOWN_HELD})
    assert harness.world.usage[("publication_target", TARGET)].status == "committed"
    assert await harness.service.remaining_daily_credits(principal) == 300 - PUBLISHED_CHARGE - UNKNOWN_HELD


async def test_a_final_release_after_settlement_removes_the_hold_from_the_daily_total(harness: Harness) -> None:
    principal = await settled_with_an_unknown_target(harness)

    await changed(harness, before=UNKNOWN_HELD, after=0, held=False)

    assert harness.world.usage[("publication", PUBLICATION)].charged == PUBLISHED_CHARGE
    assert ("publication_target", TARGET) not in harness.world.usage
    assert await harness.service.remaining_daily_credits(principal) == 300 - PUBLISHED_CHARGE


async def test_an_unknown_target_found_published_after_settlement_counts_its_charge_once(harness: Harness) -> None:
    principal = await settled_with_an_unknown_target(harness)

    await changed(harness, before=UNKNOWN_HELD, after=UNKNOWN_HELD, held=False)

    assert harness.world.usage[("publication_target", TARGET)].status == "committed"
    assert await harness.service.remaining_daily_credits(principal) == 300 - PUBLISHED_CHARGE - UNKNOWN_HELD


async def test_a_retried_target_left_unknown_and_released_finally_counts_nothing(harness: Harness) -> None:
    principal = await settled_with_an_unknown_target(harness)
    await retry(harness, UNKNOWN_HELD, before=UNKNOWN_HELD)

    await changed(harness, before=UNKNOWN_HELD, after=0, held=False)

    assert harness.world.usage[("publication_target", TARGET)].status == "released"
    assert await harness.service.remaining_daily_credits(principal) == 300 - PUBLISHED_CHARGE
