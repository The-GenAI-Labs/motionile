import asyncio
from dataclasses import replace
from typing import Any
from uuid import UUID

import pytest
from pydantic import ValidationError
from tests.unit.modules.generation.support import Harness, storyboard_content

from motionile.core.ids import new_id
from motionile.engine.ai.job_options import WebSearchMode
from motionile.engine.ai.ports import SkillLayer
from motionile.modules.generation import (
    EstimateRequest,
    JobInsufficientCreditsError,
    JobOptionsInvalidError,
    PinnedSkillsUnfitError,
    SkillTryRequest,
)
from motionile.modules.generation.exceptions import PreviewVoiceNotAllowedError
from motionile.modules.generation.options import OptionInputs
from motionile.modules.generation.ports import UserPreferences
from motionile.modules.generation.schemas import JobCreateRequest, JobOptionsOverrides, JobOptionsRequest, ReviseRequest
from motionile.modules.knowledge import SourceNotFoundError, SourceNotReadyError


def estimate_options(**overrides: Any) -> EstimateRequest:
    return EstimateRequest(options=JobOptionsRequest(duration_seconds=60, **overrides))


async def test_ready_sources_of_the_caller_are_recorded_in_the_options(harness: Harness) -> None:
    await harness.fund(500)
    first = harness.sources.add(harness.user_id)
    second = harness.sources.add(harness.user_id)

    view = await harness.service.create(
        harness.session, harness.user_id, harness.request(source_ids=[first, second]), harness.key()
    )

    assert view.options.source_ids == [first, second]
    assert harness.options_of(harness.world.jobs[view.id]).source_ids == [first, second]


async def test_another_users_source_behaves_as_a_missing_one(harness: Harness) -> None:
    await harness.fund(500)
    foreign = harness.sources.add(harness.other_id)
    missing = new_id()

    for source_id in (foreign, missing):
        with pytest.raises(SourceNotFoundError) as caught:
            await harness.service.create(
                harness.session, harness.user_id, harness.request(source_ids=[source_id]), harness.key()
            )
        assert caught.value.status_code == 404
        assert caught.value.code == "knowledge_source_not_found"
    assert harness.world.jobs == {}
    assert harness.wallet() == (500, 0)


async def test_a_source_that_is_not_ready_cannot_be_attached(harness: Harness) -> None:
    await harness.fund(500)
    pending = harness.sources.add(harness.user_id, ready=False)

    with pytest.raises(SourceNotReadyError) as caught:
        await harness.service.create(
            harness.session, harness.user_id, harness.request(source_ids=[pending]), harness.key()
        )

    assert caught.value.status_code == 409


def test_at_most_ten_unique_sources_are_accepted() -> None:
    with pytest.raises(ValidationError):
        JobOptionsRequest(duration_seconds=60, source_ids=[new_id() for _ in range(11)])
    repeated = new_id()
    with pytest.raises(ValidationError):
        JobOptionsRequest(duration_seconds=60, source_ids=[repeated, repeated])


def test_at_most_six_unique_pins_are_accepted() -> None:
    with pytest.raises(ValidationError):
        JobOptionsRequest(duration_seconds=60, pinned_skill_ids=[new_id() for _ in range(7)])
    repeated = new_id()
    with pytest.raises(ValidationError):
        JobOptionsRequest(duration_seconds=60, pinned_skill_ids=[repeated, repeated])


@pytest.mark.parametrize(
    ("preference", "expected_mode", "expected_credits"),
    [("auto", "auto", 145), ("on", "on", 145), ("off", "off", 140)],
)
async def test_an_omitted_web_search_mode_is_resolved_from_the_preference_at_creation(
    harness: Harness, preference: WebSearchMode, expected_mode: str, expected_credits: int
) -> None:
    await harness.fund(500)
    harness.preferences.preferences = UserPreferences(web_search_default=preference)

    view = await harness.service.create(harness.session, harness.user_id, harness.request(), harness.key())

    assert view.options.web_search == expected_mode
    assert view.credits_reserved == expected_credits
    assert harness.wallet() == (500, expected_credits)


async def test_an_explicit_mode_wins_over_the_preference(harness: Harness) -> None:
    await harness.fund(500)
    harness.preferences.preferences = UserPreferences(web_search_default="on")

    view = await harness.service.create(
        harness.session, harness.user_id, harness.request(web_search="off"), harness.key()
    )

    assert (view.options.web_search, view.credits_reserved) == ("off", 140)


async def test_the_estimate_shows_the_premium_and_the_published_parameters(harness: Harness) -> None:
    harness.preferences.preferences = UserPreferences(web_search_default="auto")

    on = await harness.service.estimate(harness.session, harness.user_id, estimate_options())
    off = await harness.service.estimate(harness.session, harness.user_id, estimate_options(web_search="off"))

    assert (on.credits, on.web_search, on.web_search_credits) == (145, "auto", 5)
    assert (off.credits, off.web_search, off.web_search_credits) == (140, "off", 0)
    assert (on.preview, on.preview_credits) == (False, 0)
    assert (on.parameters.web_search_credits, on.parameters.preview_credits) == (5, 15)


async def test_the_premium_follows_the_platform_setting(harness: Harness) -> None:
    harness.reader.values["charging.web_search_credits"] = 12
    harness.preferences.preferences = UserPreferences(web_search_default="on")

    view = await harness.service.estimate(harness.session, harness.user_id, estimate_options())

    assert (view.credits, view.web_search_credits) == (152, 12)


async def test_a_pinned_style_skill_sets_the_job_style(harness: Harness) -> None:
    await harness.fund(500)
    pinned = harness.pins.add(harness.user_id, "my-style", SkillLayer.STYLE)

    view = await harness.service.create(
        harness.session, harness.user_id, harness.request(pinned_skill_ids=[pinned]), harness.key()
    )

    assert view.options.style == "my-style"
    assert view.options.pinned_skill_ids == [pinned]


async def test_a_different_explicit_style_conflicts_with_a_pinned_style_skill(harness: Harness) -> None:
    await harness.fund(500)
    pinned = harness.pins.add(harness.user_id, "my-style", SkillLayer.STYLE)

    with pytest.raises(PinnedSkillsUnfitError) as caught:
        await harness.service.create(
            harness.session,
            harness.user_id,
            harness.request(pinned_skill_ids=[pinned], style="whiteboard"),
            harness.key(),
        )

    assert caught.value.code == "pinned_skills_unfit"
    assert caught.value.status_code == 422
    assert caught.value.extensions["reason"] == "pin_style_conflict"


async def test_pinned_visual_skills_keep_the_requested_style(harness: Harness) -> None:
    await harness.fund(500)
    pinned = harness.pins.add(harness.user_id, "my-diagrams", SkillLayer.VISUAL)

    view = await harness.service.create(
        harness.session, harness.user_id, harness.request(pinned_skill_ids=[pinned], style="whiteboard"), harness.key()
    )

    assert view.options.style == "whiteboard"


async def test_the_pin_check_uses_the_skill_token_budget_setting(harness: Harness) -> None:
    await harness.fund(500)
    harness.reader.values["ai.skill_token_budget"] = 5_000
    pinned = harness.pins.add(harness.user_id, "my-diagrams", SkillLayer.VISUAL)

    await harness.service.create(
        harness.session, harness.user_id, harness.request(pinned_skill_ids=[pinned]), harness.key()
    )

    assert harness.pins.budgets == [5_000]


async def test_pins_that_do_not_fit_fail_before_anything_is_reserved(harness: Harness) -> None:
    await harness.fund(500)
    large = harness.pins.add(harness.user_id, "big-one", SkillLayer.DOMAIN, tokens=20_000)

    with pytest.raises(PinnedSkillsUnfitError) as caught:
        await harness.service.create(
            harness.session, harness.user_id, harness.request(pinned_skill_ids=[large]), harness.key()
        )

    assert caught.value.extensions["reason"] == "pin_token_budget"
    assert "big-one" not in str(caught.value.detail)
    assert harness.wallet() == (500, 0)
    assert harness.world.jobs == {}


@pytest.mark.parametrize(
    ("setup", "reason"),
    [
        ("missing", "pin_not_found"),
        ("foreign", "pin_not_found"),
        ("disabled", "pin_disabled"),
        ("unready", "pin_not_ready"),
    ],
)
async def test_an_unusable_pin_reports_its_stable_reason(harness: Harness, setup: str, reason: str) -> None:
    await harness.fund(500)
    skill_id = new_id()
    if setup == "foreign":
        skill_id = harness.pins.add(harness.other_id, "theirs", SkillLayer.VISUAL)
    if setup in {"disabled", "unready"}:
        skill_id = harness.pins.add(harness.user_id, "mine", SkillLayer.VISUAL)
        (harness.pins.disabled if setup == "disabled" else harness.pins.unready).add(skill_id)

    with pytest.raises(PinnedSkillsUnfitError) as caught:
        await harness.service.create(
            harness.session, harness.user_id, harness.request(pinned_skill_ids=[skill_id]), harness.key()
        )

    assert caught.value.extensions["reason"] == reason
    assert caught.value.extensions["skillId"] == str(skill_id)


@pytest.mark.parametrize(
    ("layer", "count", "reason"),
    [
        (SkillLayer.STYLE, 2, "pin_style_limit"),
        (SkillLayer.VISUAL, 4, "pin_visual_limit"),
        (SkillLayer.DOMAIN, 3, "pin_domain_limit"),
    ],
)
async def test_the_layer_limits_apply_to_pins(harness: Harness, layer: SkillLayer, count: int, reason: str) -> None:
    await harness.fund(500)
    pins = [harness.pins.add(harness.user_id, f"skill-{index}", layer) for index in range(count)]

    with pytest.raises(PinnedSkillsUnfitError) as caught:
        await harness.service.create(
            harness.session, harness.user_id, harness.request(pinned_skill_ids=pins), harness.key()
        )

    assert caught.value.extensions["reason"] == reason


def preview_request(**changes: Any) -> SkillTryRequest:
    return SkillTryRequest(query="How does TCP work?", **changes)


async def test_trying_a_skill_creates_a_preview_job_at_the_preview_price(harness: Harness) -> None:
    await harness.fund(500)
    skill_id = harness.pins.add(harness.user_id, "my-diagrams", SkillLayer.VISUAL)

    view = await harness.service.try_skill(harness.session, harness.user_id, skill_id, preview_request(), "try-1")

    options = view.options
    assert (options.preview, options.duration_seconds, options.aspects) == (True, 10, ["16:9"])
    assert (options.review_storyboard, options.web_search, options.pinned_skill_ids) == (False, "off", [skill_id])
    assert (view.credits_estimated, view.credits_reserved) == (15, 15)
    assert harness.wallet() == (500, 15)
    assert harness.dispatch.runs == [view.id]


async def test_trying_a_skill_twice_with_one_key_creates_one_job(harness: Harness) -> None:
    await harness.fund(500)
    skill_id = harness.pins.add(harness.user_id, "my-diagrams", SkillLayer.VISUAL)

    first = await harness.service.try_skill(harness.session, harness.user_id, skill_id, preview_request(), "same")
    second = await harness.service.try_skill(harness.session, harness.user_id, skill_id, preview_request(), "same")

    assert first.id == second.id
    assert harness.wallet() == (500, 15)


async def test_a_preview_key_does_not_collide_with_a_job_key(harness: Harness) -> None:
    await harness.fund(500)
    skill_id = harness.pins.add(harness.user_id, "my-diagrams", SkillLayer.VISUAL)

    job = await harness.service.create(harness.session, harness.user_id, harness.request(), "same")
    preview = await harness.service.try_skill(harness.session, harness.user_id, skill_id, preview_request(), "same")

    assert job.id != preview.id


async def test_a_preview_needs_one_of_the_callers_own_skills(harness: Harness) -> None:
    await harness.fund(500)
    builtin = harness.pins.add(None, "flow-diagrams", SkillLayer.VISUAL)
    foreign = harness.pins.add(harness.other_id, "theirs", SkillLayer.VISUAL)

    with pytest.raises(PinnedSkillsUnfitError) as built_in:
        await harness.service.try_skill(harness.session, harness.user_id, builtin, preview_request(), "a")
    with pytest.raises(PinnedSkillsUnfitError) as other:
        await harness.service.try_skill(harness.session, harness.user_id, foreign, preview_request(), "b")

    assert built_in.value.extensions["reason"] == "preview_needs_own_skill"
    assert other.value.extensions["reason"] == "pin_not_found"
    assert harness.wallet() == (500, 0)


@pytest.mark.parametrize("flag", ["disabled", "unready"])
async def test_a_skill_that_is_disabled_or_not_passed_cannot_be_tried(harness: Harness, flag: str) -> None:
    await harness.fund(500)
    skill_id = harness.pins.add(harness.user_id, "mine", SkillLayer.VISUAL)
    getattr(harness.pins, flag).add(skill_id)

    with pytest.raises(PinnedSkillsUnfitError):
        await harness.service.try_skill(harness.session, harness.user_id, skill_id, preview_request(), "x")


def preview_inputs(**changes: Any) -> OptionInputs:
    return OptionInputs(duration_seconds=10, preview=True, music_given=True, **changes)


async def test_a_preview_cannot_search_the_web_or_pin_other_than_one_skill(harness: Harness) -> None:
    first = harness.pins.add(harness.user_id, "first", SkillLayer.VISUAL)
    second = harness.pins.add(harness.user_id, "second", SkillLayer.VISUAL)

    for inputs in (
        preview_inputs(pinned_skill_ids=[first], web_search="on"),
        preview_inputs(pinned_skill_ids=[first, second]),
        preview_inputs(),
    ):
        with pytest.raises(JobOptionsInvalidError):
            await harness.resolver.resolve(harness.session, harness.user_id, inputs)


async def test_a_preview_must_last_ten_seconds_with_one_aspect_and_no_review(harness: Harness) -> None:
    pinned = harness.pins.add(harness.user_id, "mine", SkillLayer.VISUAL)

    for changes in (
        {"aspects": ["16:9", "9:16"]},
        {"review_storyboard": True},
        {"duration_seconds": 30},
    ):
        inputs = replace(preview_inputs(pinned_skill_ids=[pinned]), **changes)
        with pytest.raises(JobOptionsInvalidError):
            await harness.resolver.resolve(harness.session, harness.user_id, inputs)


@pytest.mark.parametrize("model", [JobCreateRequest, EstimateRequest])
def test_the_public_job_schemas_refuse_the_preview_flag(model: type[JobCreateRequest | EstimateRequest]) -> None:
    options = {"durationSeconds": 10, "preview": True, "pinnedSkillIds": [str(new_id())]}
    document = (
        {"query": "How does TCP work?", "options": options} if model is JobCreateRequest else {"options": options}
    )

    with pytest.raises(ValidationError) as caught:
        model.model_validate(document)

    assert caught.value.errors()[0]["type"] == "extra_forbidden"
    assert "preview" in caught.value.errors()[0]["loc"]


def test_the_revision_overrides_refuse_the_preview_flag() -> None:
    with pytest.raises(ValidationError) as caught:
        ReviseRequest.model_validate({"instructions": "Shorter", "options": {"preview": True}})

    assert caught.value.errors()[0]["type"] == "extra_forbidden"


async def test_a_regular_short_job_with_a_pinned_skill_pays_the_formula_not_the_preview_price(
    harness: Harness,
) -> None:
    await harness.fund(500)
    pinned = harness.pins.add(harness.user_id, "my-diagrams", SkillLayer.VISUAL)

    view = await harness.service.create(
        harness.session,
        harness.user_id,
        JobCreateRequest(
            query="How does TCP work?",
            options=JobOptionsRequest(duration_seconds=10, pinned_skill_ids=[pinned], web_search="off"),
        ),
        harness.key(),
    )

    assert view.options.preview is False
    assert view.credits_reserved == 20 + 2 * 10


async def test_a_preview_uses_a_built_in_voice_when_the_default_voice_is_cloned(harness: Harness) -> None:
    await harness.fund(500)
    cloned = new_id()
    harness.voices.cloned.add(cloned)
    harness.preferences.preferences = UserPreferences(default_voice_id=cloned, web_search_default="off")
    skill_id = harness.pins.add(harness.user_id, "my-diagrams", SkillLayer.VISUAL)

    view = await harness.service.try_skill(
        harness.session, harness.user_id, skill_id, preview_request(), "cloned-default"
    )

    assert view.options.voice_id == harness.voices.default.voice_id
    assert (view.options.voice_is_cloned, view.credits_reserved) == (False, 15)


async def test_a_preview_keeps_a_built_in_default_voice(harness: Harness) -> None:
    await harness.fund(500)
    built_in = new_id()
    harness.preferences.preferences = UserPreferences(default_voice_id=built_in, web_search_default="off")
    skill_id = harness.pins.add(harness.user_id, "my-diagrams", SkillLayer.VISUAL)

    view = await harness.service.try_skill(
        harness.session, harness.user_id, skill_id, preview_request(), "builtin-default"
    )

    assert view.options.voice_id == built_in


async def test_a_preview_refuses_an_explicit_cloned_voice_without_reserving(harness: Harness) -> None:
    await harness.fund(500)
    cloned = new_id()
    harness.voices.cloned.add(cloned)
    skill_id = harness.pins.add(harness.user_id, "my-diagrams", SkillLayer.VISUAL)

    with pytest.raises(PreviewVoiceNotAllowedError) as caught:
        await harness.service.try_skill(
            harness.session, harness.user_id, skill_id, preview_request(voice_id=cloned), "cloned-explicit"
        )

    assert (caught.value.status_code, caught.value.code) == (422, "preview_voice_not_allowed")
    assert harness.wallet() == (500, 0)
    assert harness.world.jobs == {}


async def test_a_regular_job_with_a_cloned_voice_still_pays_the_voice_premium(harness: Harness) -> None:
    await harness.fund(500)
    cloned = new_id()
    harness.voices.cloned.add(cloned)

    view = await harness.service.create(
        harness.session, harness.user_id, harness.request(voice_id=cloned, web_search="off"), harness.key()
    )

    assert view.options.voice_is_cloned is True
    assert view.credits_reserved == 140 + 10


async def test_concurrent_trials_with_different_keys_cannot_overspend_a_tight_balance(harness: Harness) -> None:
    await harness.fund(20)
    skill_id = harness.pins.add(harness.user_id, "my-diagrams", SkillLayer.VISUAL)

    outcomes = await asyncio.gather(
        *(
            harness.service.try_skill(harness.session, harness.user_id, skill_id, preview_request(), f"key-{index}")
            for index in range(2)
        ),
        return_exceptions=True,
    )

    created = [item for item in outcomes if not isinstance(item, BaseException)]
    refused = [item for item in outcomes if isinstance(item, JobInsufficientCreditsError)]
    assert (len(created), len(refused)) == (1, 1)
    assert harness.wallet() == (20, 15)


async def test_concurrent_trials_with_one_key_create_one_job_and_reserve_once(harness: Harness) -> None:
    await harness.fund(500)
    skill_id = harness.pins.add(harness.user_id, "my-diagrams", SkillLayer.VISUAL)

    views = await asyncio.gather(
        *(
            harness.service.try_skill(harness.session, harness.user_id, skill_id, preview_request(), "one-key")
            for _ in range(3)
        )
    )

    assert len({view.id for view in views}) == 1
    assert harness.wallet() == (500, 15)
    assert len(harness.world.jobs) == 1


async def completed_parent(harness: Harness, **options: Any) -> UUID:
    await harness.fund(1_000)
    created = await harness.service.create(harness.session, harness.user_id, harness.request(**options), harness.key())
    parent = harness.world.jobs[created.id]
    parent.status = "rendering"
    await harness.service.complete_job(harness.session, parent.id, 60_000)
    harness.world.add_storyboard(parent, storyboard_content(), approved_at=parent.created_at)
    return parent.id


async def test_a_revision_inherits_sources_pins_mode_and_card_from_its_parent(harness: Harness) -> None:
    source = harness.sources.add(harness.user_id)
    pinned = harness.pins.add(harness.user_id, "my-diagrams", SkillLayer.VISUAL)
    parent_id = await completed_parent(
        harness, source_ids=[source], pinned_skill_ids=[pinned], web_search="on", show_sources_card=True
    )

    view = await harness.service.revise(
        harness.transaction, harness.user_id, parent_id, ReviseRequest(instructions="Shorter"), harness.key()
    )

    options = view.options
    assert (options.source_ids, options.pinned_skill_ids) == ([source], [pinned])
    assert (options.web_search, options.show_sources_card, options.preview) == ("on", True, False)
    assert view.credits_reserved == 145


async def test_a_revision_can_change_what_it_inherited(harness: Harness) -> None:
    source = harness.sources.add(harness.user_id)
    parent_id = await completed_parent(harness, source_ids=[source], web_search="on", show_sources_card=True)

    view = await harness.service.revise(
        harness.transaction,
        harness.user_id,
        parent_id,
        ReviseRequest(
            instructions="Shorter",
            options=JobOptionsOverrides(source_ids=[], web_search="off", show_sources_card=False),
        ),
        harness.key(),
    )

    assert (view.options.source_ids, view.options.web_search, view.options.show_sources_card) == ([], "off", False)
    assert view.credits_reserved == 140


async def test_a_revision_cannot_attach_another_users_source(harness: Harness) -> None:
    parent_id = await completed_parent(harness)
    foreign = harness.sources.add(harness.other_id)

    with pytest.raises(SourceNotFoundError):
        await harness.service.revise(
            harness.transaction,
            harness.user_id,
            parent_id,
            ReviseRequest(instructions="Shorter", options=JobOptionsOverrides(source_ids=[foreign])),
            harness.key(),
        )


async def test_revising_a_preview_gives_a_regular_job(harness: Harness) -> None:
    await harness.fund(1_000)
    skill_id = harness.pins.add(harness.user_id, "my-diagrams", SkillLayer.VISUAL)
    preview = await harness.service.try_skill(harness.session, harness.user_id, skill_id, preview_request(), "p")
    job = harness.world.jobs[preview.id]
    job.status = "rendering"
    await harness.service.complete_job(harness.session, job.id, 10_000)
    harness.world.add_storyboard(job, storyboard_content(), approved_at=job.created_at)

    view = await harness.service.revise(
        harness.transaction,
        harness.user_id,
        job.id,
        ReviseRequest(instructions="Add a closing line", options=JobOptionsOverrides(duration_seconds=30)),
        harness.key(),
    )

    assert (view.options.preview, view.options.duration_seconds) == (False, 30)
    assert view.credits_reserved == 20 + 2 * 30
