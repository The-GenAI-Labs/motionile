from typing import Any
from uuid import UUID

import pytest
from tests.unit.modules.generation.support import Harness

from motionile.engine.ai.job_options import WebSearchMode
from motionile.engine.ai.ports import SkillLayer
from motionile.modules.generation import JobInsufficientCreditsError, SkillTryRequest
from motionile.modules.generation.ports import UserPreferences


async def running_job(harness: Harness, funds: int = 1_000, **options: Any) -> UUID:
    await harness.fund(funds)
    created = await harness.service.create(harness.session, harness.user_id, harness.request(**options), harness.key())
    harness.world.jobs[created.id].status = "rendering"
    return created.id


async def finish(harness: Harness, job_id: UUID, searched: bool, duration_ms: int = 60_000) -> int | None:
    if searched:
        harness.context.searched.add(job_id)
    return await harness.service.complete_job(harness.session, job_id, duration_ms)


async def test_a_search_that_ran_is_charged_with_its_premium(harness: Harness) -> None:
    job_id = await running_job(harness, web_search="on")

    charged = await finish(harness, job_id, searched=True)

    assert charged == 145
    assert harness.world.jobs[job_id].credits_charged == 145
    assert harness.wallet() == (1_000 - 145, 0)


async def test_a_search_that_did_not_run_releases_the_premium(harness: Harness) -> None:
    job_id = await running_job(harness, web_search="auto")
    assert harness.wallet() == (1_000, 145)

    charged = await finish(harness, job_id, searched=False)

    assert charged == 140
    assert harness.wallet() == (1_000 - 140, 0)


async def test_a_job_with_the_search_off_never_pays_the_premium_even_if_the_flag_is_set(harness: Harness) -> None:
    job_id = await running_job(harness, web_search="off")

    charged = await finish(harness, job_id, searched=True)

    assert charged == 140


async def test_the_charge_is_capped_by_the_reservation_when_the_premium_rises_meanwhile(harness: Harness) -> None:
    job_id = await running_job(harness, web_search="on")
    harness.reader.values["charging.web_search_credits"] = 50

    charged = await finish(harness, job_id, searched=True)

    assert charged == 145
    assert harness.wallet() == (1_000 - 145, 0)


async def test_a_shorter_video_with_a_search_costs_the_shorter_formula_plus_the_premium(harness: Harness) -> None:
    job_id = await running_job(harness, web_search="on")

    charged = await finish(harness, job_id, searched=True, duration_ms=30_000)

    assert charged == 20 + 2 * 30 + 5
    assert harness.wallet() == (1_000 - charged, 0)


async def test_a_failed_job_releases_the_premium_too(harness: Harness) -> None:
    job_id = await running_job(harness, web_search="on")
    harness.context.searched.add(job_id)

    await harness.service.fail_job(harness.session, job_id, "scene_failed", "It failed")

    assert harness.wallet() == (1_000, 0)


async def test_a_preview_is_charged_exactly_the_preview_price(harness: Harness) -> None:
    await harness.fund(500)
    skill_id = harness.pins.add(harness.user_id, "my-diagrams", SkillLayer.VISUAL)
    view = await harness.service.try_skill(
        harness.session, harness.user_id, skill_id, SkillTryRequest(query="How does TCP work?"), "k"
    )
    harness.world.jobs[view.id].status = "rendering"

    charged = await finish(harness, view.id, searched=True, duration_ms=12_000)

    assert charged == 15
    assert harness.wallet() == (500 - 15, 0)


async def test_the_preview_price_follows_the_platform_setting(harness: Harness) -> None:
    harness.reader.values["skills.preview_credits"] = 9
    await harness.fund(500)
    skill_id = harness.pins.add(harness.user_id, "my-diagrams", SkillLayer.VISUAL)

    view = await harness.service.try_skill(
        harness.session, harness.user_id, skill_id, SkillTryRequest(query="How does TCP work?"), "k"
    )

    assert (view.credits_reserved, harness.wallet()) == (9, (500, 9))


async def test_a_preview_is_refused_when_the_balance_is_below_the_preview_price(harness: Harness) -> None:
    await harness.fund(10)
    skill_id = harness.pins.add(harness.user_id, "my-diagrams", SkillLayer.VISUAL)

    with pytest.raises(JobInsufficientCreditsError) as caught:
        await harness.service.try_skill(
            harness.session, harness.user_id, skill_id, SkillTryRequest(query="How does TCP work?"), "k"
        )

    assert caught.value.extensions == {"available": 10, "required": 15, "shortfall": 5}


async def test_the_premium_counts_toward_the_available_balance(harness: Harness) -> None:
    await harness.fund(142)
    harness.preferences.preferences = UserPreferences(web_search_default="auto")

    with pytest.raises(JobInsufficientCreditsError) as caught:
        await harness.service.create(harness.session, harness.user_id, harness.request(), harness.key())

    assert caught.value.extensions["required"] == 145
    assert harness.wallet() == (142, 0)


@pytest.mark.parametrize("mode", ["auto", "on"])
async def test_two_jobs_cannot_reserve_more_than_the_balance_with_the_premium(
    harness: Harness, mode: WebSearchMode
) -> None:
    await harness.fund(200)
    await harness.service.create(harness.session, harness.user_id, harness.request(web_search=mode), harness.key())

    with pytest.raises(JobInsufficientCreditsError):
        await harness.service.create(harness.session, harness.user_id, harness.request(web_search=mode), harness.key())

    assert harness.wallet() == (200, 145)


async def test_completion_defers_the_memory_proposals(harness: Harness) -> None:
    job_id = await running_job(harness)

    await finish(harness, job_id, searched=False)

    assert harness.completed == [job_id]


async def test_a_second_completion_defers_nothing(harness: Harness) -> None:
    job_id = await running_job(harness)
    await finish(harness, job_id, searched=False)

    again = await harness.service.complete_job(harness.session, job_id, 60_000)

    assert again is None
    assert harness.completed == [job_id]
