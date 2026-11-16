from collections.abc import Sequence
from dataclasses import replace
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.scene_support import load_scene_fixture
from tests.unit.modules.generation.support import Harness, storyboard_content, valid_storyboard

from motionile.core.ids import new_id
from motionile.engine.ai.guardrails import PolicyCode
from motionile.engine.ai.job_options import JobOptions, JobStatus
from motionile.engine.ai.ports import LoadedSkill, SkillLayer, SkillSummary
from motionile.engine.ai.scenes.models import SceneModule
from motionile.engine.ai.scenes.versions import SubmittedSceneModule
from motionile.engine.ai.storyboard import Storyboard
from motionile.engine.render.models import ValidationIssue, ValidationReport
from motionile.modules.generation import (
    CreateQuoteRequest,
    CustomQuoteOptions,
    CustomQuoteRequest,
    CustomRenderOptions,
    CustomRenderRequest,
    InputRefusedError,
    JobNotRevisableError,
    MaxCreditsExceededError,
    PinnedSkillsUnfitError,
    ReviseQuoteRequest,
    SceneValidationRequest,
    StoryboardValidationRequest,
    SubmissionInvalidError,
)
from motionile.modules.generation.charging import CompletionFacts
from motionile.modules.generation.schemas import JobOptionsRequest, ReviseRequest
from motionile.modules.generation.service import GenerationService
from motionile.modules.generation.submissions import preflight_scope

FUNDS = 500
CUSTOM_ESTIMATE = 10 + 60
REPAIR_ESTIMATE = CUSTOM_ESTIMATE + 35


def modules_for(storyboard: Storyboard, broken: str | None = None) -> list[SubmittedSceneModule]:
    return [
        load_scene_fixture("broken-syntax" if scene.id == broken else "default", scene.id)
        for scene in storyboard.scenes
    ]


def render_request(
    storyboard: Storyboard | None = None, *, broken: str | None = None, **options: Any
) -> CustomRenderRequest:
    board = storyboard or valid_storyboard()
    return CustomRenderRequest(
        storyboard=board, scenes=modules_for(board, broken), options=CustomRenderOptions(**options)
    )


async def submit(harness: Harness, request: CustomRenderRequest | None = None, **kwargs: Any) -> UUID:
    view = await harness.service.create_custom_job(
        harness.transaction,
        harness.user_id,
        request or render_request(),
        idempotency_key=kwargs.pop("key", harness.key()),
        max_credits=kwargs.pop("max_credits", 1_000),
        **kwargs,
    )
    return view.id


async def test_a_valid_storyboard_is_reported_valid_with_per_scene_estimates(harness: Harness) -> None:
    report = await harness.service.validate_storyboard(
        harness.transaction, harness.user_id, StoryboardValidationRequest(storyboard=valid_storyboard())
    )

    assert report.valid
    assert report.errors == []
    assert report.target_duration_seconds == 60
    assert [scene.scene_id for scene in report.scenes] == [f"scene-{index}" for index in range(4)]
    assert all(scene.words == 36 and scene.target_seconds == 15 for scene in report.scenes)
    assert report.estimated_duration_seconds == pytest.approx(sum(scene.estimated_seconds for scene in report.scenes))
    assert report.limits.min_words_per_second == 2.0
    (texts,) = harness.guard.submissions
    assert "How TCP works" in texts
    assert harness.world.jobs == {}
    assert harness.credit_store.wallets == {}


async def test_speaking_rate_and_duration_problems_point_at_their_scenes(harness: Harness) -> None:
    content = storyboard_content()
    content["scenes"][1]["targetDurationMs"] = 5_000
    storyboard = Storyboard.model_validate(content)

    report = await harness.service.validate_storyboard(
        harness.transaction, harness.user_id, StoryboardValidationRequest(storyboard=storyboard)
    )

    assert not report.valid
    codes = {(error.code, error.path) for error in report.errors}
    assert ("speaking_rate_high", "storyboard.scenes.1") in codes
    assert ("total_duration", "storyboard") in codes


async def test_citations_must_belong_to_the_callers_own_sources(harness: Harness) -> None:
    source_id, owned, foreign = harness.sources.add(harness.user_id), new_id(), new_id()
    harness.context.source_chunks[(harness.user_id, source_id)] = {owned}
    content = storyboard_content()
    content["scenes"][0]["citations"] = [str(owned)]
    content["scenes"][1]["citations"] = [str(foreign)]
    storyboard = Storyboard.model_validate(content)

    report = await harness.service.validate_storyboard(
        harness.transaction,
        harness.user_id,
        StoryboardValidationRequest(storyboard=storyboard, source_ids=[source_id]),
    )

    assert [(error.code, error.path) for error in report.errors] == [("citation_unknown", "storyboard.scenes.1")]
    assert str(foreign) not in report.errors[0].message


async def test_a_guard_refusal_is_reported_without_naming_the_field(harness: Harness) -> None:
    harness.guard.refuse_with = PolicyCode.PROMPT_INJECTION

    report = await harness.service.validate_storyboard(
        harness.transaction, harness.user_id, StoryboardValidationRequest(storyboard=valid_storyboard())
    )

    assert not report.valid
    assert [(error.code, error.path) for error in report.errors] == [("policy_prompt_injection", "storyboard")]


async def test_an_unknown_style_is_an_options_error(harness: Harness) -> None:
    storyboard = Storyboard.model_validate(storyboard_content(styleSkill="blueprint"))

    report = await harness.service.validate_storyboard(
        harness.transaction, harness.user_id, StoryboardValidationRequest(storyboard=storyboard)
    )

    assert [(error.code, error.path) for error in report.errors] == [("style_not_found", "options")]


async def test_valid_scenes_are_checked_in_the_sandbox_for_one_aspect_without_a_job(harness: Harness) -> None:
    storyboard = valid_storyboard()

    report = await harness.service.validate_scenes(
        harness.transaction,
        harness.user_id,
        SceneValidationRequest(storyboard=storyboard, scenes=modules_for(storyboard)),
    )

    assert report.valid
    assert report.sandbox_checked
    assert report.sandbox.outcome == "passed"
    assert report.sandbox.aspect == "16:9"
    (scope, request) = harness.preflight.calls[0]
    assert scope == preflight_scope(harness.user_id)
    assert [aspect.value for aspect in request.aspects] == ["16:9"]
    assert [scene.id for scene in request.narration.scenes] == [scene.id for scene in storyboard.scenes]
    assert 'data-scene="scene-0"' in request.html
    assert harness.world.jobs == {}
    assert harness.credit_store.wallets == {}


async def test_static_findings_skip_the_sandbox(harness: Harness) -> None:
    storyboard = valid_storyboard()

    report = await harness.service.validate_scenes(
        harness.transaction,
        harness.user_id,
        SceneValidationRequest(storyboard=storyboard, scenes=modules_for(storyboard, "scene-2")),
    )

    assert not report.valid
    assert report.sandbox.outcome == "not_run"
    assert harness.preflight.calls == []
    broken = next(scene for scene in report.scenes if scene.scene_id == "scene-2")
    assert not broken.valid
    assert "builder_syntax" in {issue.code for issue in broken.issues}


async def test_a_slow_sandbox_returns_an_unchecked_report_with_a_retry_hint(harness: Harness) -> None:
    harness.preflight.timeout = True
    storyboard = valid_storyboard()

    report = await harness.service.validate_scenes(
        harness.transaction,
        harness.user_id,
        SceneValidationRequest(storyboard=storyboard, scenes=modules_for(storyboard)),
    )

    assert not report.valid
    assert not report.sandbox_checked
    assert report.sandbox.outcome == "timed_out"
    assert report.sandbox.retry_after_seconds == 15


async def test_sandbox_issues_are_grouped_by_scene_and_document(harness: Harness) -> None:
    harness.preflight.report = ValidationReport(
        issues=(
            ValidationIssue(code="font_too_small", severity="error", kind="layout", message="small", scene="scene-1"),
            ValidationIssue(code="page_error", severity="error", kind="runtime", message="boom"),
        )
    )
    storyboard = valid_storyboard()

    report = await harness.service.validate_scenes(
        harness.transaction,
        harness.user_id,
        SceneValidationRequest(storyboard=storyboard, scenes=modules_for(storyboard)),
    )

    assert not report.valid
    assert report.sandbox.outcome == "failed"
    assert report.sandbox.errors == 2
    assert [issue.code for issue in report.document_issues] == ["page_error"]
    flagged = {scene.scene_id for scene in report.scenes if not scene.valid}
    assert flagged == {"scene-1"}


async def test_missing_modules_and_an_unknown_aspect_are_reported(harness: Harness) -> None:
    storyboard = valid_storyboard()

    report = await harness.service.validate_scenes(
        harness.transaction,
        harness.user_id,
        SceneValidationRequest(storyboard=storyboard, scenes=modules_for(storyboard)[:3], aspect="9:16"),
    )

    assert {error.code for error in report.errors} == {"module_missing", "aspect_not_in_storyboard"}
    assert harness.preflight.calls == []


async def test_a_custom_render_reserves_the_custom_estimate_and_seeds_an_approved_storyboard(harness: Harness) -> None:
    await harness.fund(FUNDS)

    job_id = await submit(harness)

    job = harness.world.jobs[job_id]
    assert (job.source, job.status, job.query) == ("mcp", "queued", "How TCP works")
    assert (job.credits_estimated, job.credits_reserved) == (CUSTOM_ESTIMATE, CUSTOM_ESTIMATE)
    assert harness.wallet() == (FUNDS, CUSTOM_ESTIMATE)
    options = JobOptions.model_validate(job.options)
    assert options.custom_render is not None
    assert not options.custom_render.auto_repair
    assert (options.duration_seconds, options.aspects, options.web_search) == (60, ["16:9"], "off")
    (row,) = [row for row in harness.world.storyboards if row.job_id == job_id]
    assert (row.version, row.origin, row.approved_by) == (1, "user", harness.user_id)
    assert row.approved_at is not None
    scenes = sorted(
        (scene for scene in harness.world.scenes if scene.storyboard_id == row.id), key=lambda s: s.position
    )
    assert [scene.scene_key for scene in scenes] == [f"scene-{index}" for index in range(4)]
    assert all(SceneModule.model_validate(scene.module).scene_id == scene.scene_key for scene in scenes)
    assert harness.world.event_types(job_id) == ["job.created", "storyboard.ready"]
    assert harness.dispatch.runs == [job_id]
    assert harness.audit.events[-1].metadata["customRender"] is True


async def test_auto_repair_adds_the_repair_allowance_and_accepts_static_findings(harness: Harness) -> None:
    await harness.fund(FUNDS)

    job_id = await submit(harness, render_request(broken="scene-1", auto_repair=True))

    assert harness.world.jobs[job_id].credits_reserved == REPAIR_ESTIMATE


async def test_an_estimate_above_max_credits_reserves_nothing(harness: Harness) -> None:
    await harness.fund(FUNDS)

    with pytest.raises(MaxCreditsExceededError) as caught:
        await submit(harness, max_credits=CUSTOM_ESTIMATE - 1)

    assert caught.value.extensions == {"estimate": CUSTOM_ESTIMATE, "maxCredits": CUSTOM_ESTIMATE - 1}
    assert harness.world.jobs == {}
    assert harness.wallet() == (FUNDS, 0)


async def test_the_same_idempotency_key_returns_the_original_job(harness: Harness) -> None:
    await harness.fund(FUNDS)

    first = await submit(harness, key="same")
    second = await submit(harness, key="same")

    assert first == second
    assert len(harness.world.jobs) == 1
    assert harness.wallet() == (FUNDS, CUSTOM_ESTIMATE)


async def test_the_reservation_hook_runs_in_the_reserving_transaction(harness: Harness) -> None:
    await harness.fund(FUNDS)
    seen: list[tuple[UUID, int, int]] = []

    async def hook(session: AsyncSession, job_id: UUID, amount: int) -> None:
        assert session is harness.session
        seen.append((job_id, amount, harness.wallet()[1]))

    job_id = await submit(harness, on_reserved=hook)

    assert seen == [(job_id, CUSTOM_ESTIMATE, CUSTOM_ESTIMATE)]


async def test_a_failing_reservation_hook_stops_the_creation(harness: Harness) -> None:
    await harness.fund(FUNDS)

    async def hook(session: AsyncSession, job_id: UUID, amount: int) -> None:
        del session, job_id, amount
        raise RuntimeError("daily limit")

    with pytest.raises(RuntimeError):
        await submit(harness, on_reserved=hook)
    assert harness.dispatch.runs == []


async def test_an_invalid_submission_is_rejected_before_the_guard_and_reserves_nothing(harness: Harness) -> None:
    await harness.fund(FUNDS)

    with pytest.raises(SubmissionInvalidError) as caught:
        await submit(harness, render_request(broken="scene-3"))

    assert {problem.path for problem in caught.value.problems} == {"scenes.3"}
    assert {error.field for error in caught.value.errors} == {"scenes.3"}
    assert harness.guard.submissions == []
    assert harness.world.jobs == {}
    assert harness.wallet() == (FUNDS, 0)


async def test_a_guard_refusal_creates_nothing(harness: Harness) -> None:
    await harness.fund(FUNDS)
    harness.guard.refuse_with = PolicyCode.PERSONAL_DATA

    with pytest.raises(InputRefusedError):
        await submit(harness)

    (texts,) = harness.guard.submissions
    assert any("ctx" not in text and text for text in texts)
    assert harness.world.jobs == {}
    assert harness.wallet() == (FUNDS, 0)
    assert harness.guard.transactions_open_during_calls == [0]


async def test_completion_charges_the_custom_formula_and_settles_the_spend(harness: Harness) -> None:
    await harness.fund(FUNDS)
    job_id = await submit(harness)
    harness.world.jobs[job_id].status = JobStatus.RENDERING.value

    charged = await harness.service.complete_job(harness.session, job_id, 55_000)

    assert charged == 10 + 55
    assert harness.wallet() == (FUNDS - 65, 0)
    assert harness.settlements == [(job_id, 65, False)]


async def test_a_failed_custom_job_releases_everything_and_shows_its_report(harness: Harness) -> None:
    await harness.fund(FUNDS)
    job_id = await submit(harness)
    job = harness.world.jobs[job_id]
    job.status = JobStatus.VALIDATING.value
    job.reports = {
        "validation": {
            "valid": False,
            "issues": [
                {
                    "code": "text_overflow",
                    "severity": "error",
                    "kind": "layout",
                    "sceneId": "scene-1",
                    "aspect": "16:9",
                    "timeMs": 1200,
                    "message": "Text overflows",
                }
            ],
        }
    }

    assert await harness.service.fail_job(harness.session, job_id, "validation_failed", "1 blocking issue(s)")
    detail = await harness.service.get(harness.session, harness.user_id, job_id)

    assert harness.wallet() == (FUNDS, 0)
    assert harness.settlements == [(job_id, None, True)]
    assert detail.error_code == "validation_failed"
    assert detail.validation_report is not None
    assert detail.validation_report.errors == 1
    assert detail.validation_report.issues[0].scene_id == "scene-1"
    assert detail.options.custom_render is not None


async def test_a_regular_job_has_no_validation_report_and_no_custom_options(harness: Harness) -> None:
    await harness.fund(FUNDS)
    view = await harness.service.create(harness.session, harness.user_id, harness.request(), harness.key())

    detail = await harness.service.get(harness.session, harness.user_id, view.id)

    assert detail.validation_report is None
    assert detail.options.custom_render is None


async def test_create_honours_max_credits_and_the_reservation_hook(harness: Harness) -> None:
    await harness.fund(FUNDS)
    seen: list[int] = []

    async def hook(session: AsyncSession, job_id: UUID, amount: int) -> None:
        del session, job_id
        seen.append(amount)

    with pytest.raises(MaxCreditsExceededError):
        await harness.service.create(
            harness.session, harness.user_id, harness.request(), harness.key(), max_credits=139
        )
    view = await harness.service.create(
        harness.session, harness.user_id, harness.request(), harness.key(), max_credits=140, on_reserved=hook
    )

    assert view.credits_reserved == 140
    assert seen == [140]


async def test_revising_a_custom_job_runs_the_regular_pipeline(harness: Harness) -> None:
    await harness.fund(FUNDS)
    parent_id = await submit(harness)
    parent = harness.world.jobs[parent_id]
    parent.status = JobStatus.COMPLETED.value

    view = await harness.service.revise(
        harness.transaction,
        harness.user_id,
        parent_id,
        ReviseRequest(instructions="Make it calmer"),
        harness.key(),
        max_credits=200,
    )

    options = JobOptions.model_validate(harness.world.jobs[view.id].options)
    assert options.custom_render is None
    assert options.revision is not None
    assert view.credits_reserved == 140


async def test_quotes_price_every_kind_of_request(harness: Harness) -> None:
    await harness.fund(FUNDS)
    create = await harness.service.quote(
        harness.session,
        harness.user_id,
        CreateQuoteRequest(kind="create", options=JobOptionsRequest(duration_seconds=60)),
    )
    custom = await harness.service.quote(
        harness.session,
        harness.user_id,
        CustomQuoteRequest(
            kind="custom", options=CustomQuoteOptions(duration_seconds=60, aspects=["16:9"], auto_repair=True)
        ),
    )

    assert (create.kind, create.formula, create.credits, create.repair_credits) == ("create", "standard", 140, 0)
    assert create.custom_parameters is None
    assert (custom.formula, custom.credits, custom.repair_credits) == ("custom", REPAIR_ESTIMATE, 35)
    assert custom.custom_parameters is not None
    assert custom.custom_parameters.repair_percent == 50
    assert custom.available_credits == FUNDS
    assert custom.affordable


async def test_a_revision_quote_needs_a_completed_parent(harness: Harness) -> None:
    await harness.fund(FUNDS)
    view = await harness.service.create(harness.session, harness.user_id, harness.request(), harness.key())
    request = ReviseQuoteRequest(kind="revise", parent_job_id=view.id)

    with pytest.raises(JobNotRevisableError):
        await harness.service.quote(harness.session, harness.user_id, request)
    harness.world.jobs[view.id].status = JobStatus.COMPLETED.value
    quoted = await harness.service.quote(harness.session, harness.user_id, request)

    assert (quoted.kind, quoted.credits) == ("revise", 140)


async def test_the_authoring_guide_is_available_from_the_service(harness: Harness) -> None:
    guide = harness.service.authoring_guide()

    assert guide.runtime_version == "runtime@1"
    assert guide.storyboard_schema["$id"] == "motionile://schemas/storyboard@2"


WEB_SEARCH_CREDITS = 5


async def test_web_search_reserves_its_credits_and_charges_them_only_when_a_search_ran(harness: Harness) -> None:
    await harness.fund(FUNDS)
    unsearched = await submit(harness, render_request(web_search="on"))
    searched = await submit(harness, render_request(web_search="on"))
    harness.context.searched.add(searched)

    for job_id in (unsearched, searched):
        assert harness.world.jobs[job_id].credits_reserved == CUSTOM_ESTIMATE + WEB_SEARCH_CREDITS
        assert JobOptions.model_validate(harness.world.jobs[job_id].options).web_search == "on"
        harness.world.jobs[job_id].status = JobStatus.RENDERING.value

    assert await harness.service.complete_job(harness.session, unsearched, 60_000) == CUSTOM_ESTIMATE
    assert await harness.service.complete_job(harness.session, searched, 60_000) == (
        CUSTOM_ESTIMATE + WEB_SEARCH_CREDITS
    )


async def test_a_custom_quote_prices_web_search(harness: Harness) -> None:
    await harness.fund(FUNDS)

    quoted = await harness.service.quote(
        harness.session,
        harness.user_id,
        CustomQuoteRequest(
            kind="custom", options=CustomQuoteOptions(duration_seconds=60, aspects=["16:9"], web_search="on")
        ),
    )

    assert (quoted.credits, quoted.web_search, quoted.web_search_credits) == (
        CUSTOM_ESTIMATE + WEB_SEARCH_CREDITS,
        "on",
        WEB_SEARCH_CREDITS,
    )


async def test_a_cited_submission_with_the_sources_card_stores_the_card_without_charging_it(harness: Harness) -> None:
    await harness.fund(FUNDS)
    source_id, chunk = harness.sources.add(harness.user_id), new_id()
    harness.context.source_chunks[(harness.user_id, source_id)] = {chunk}
    content = storyboard_content()
    content["scenes"][0]["citations"] = [str(chunk)]
    storyboard = Storyboard.model_validate(content)

    job_id = await submit(harness, render_request(storyboard, source_ids=[source_id], show_sources_card=True))

    (row,) = [row for row in harness.world.storyboards if row.job_id == job_id]
    stored = Storyboard.model_validate(row.content)
    assert stored.scenes[-1].id == "sources"
    card = next(
        scene for scene in harness.world.scenes if scene.storyboard_id == row.id and scene.scene_key == "sources"
    )
    assert (card.module, card.status) == (None, "pending")
    assert harness.world.jobs[job_id].credits_reserved == CUSTOM_ESTIMATE
    assert JobOptions.model_validate(harness.world.jobs[job_id].options).show_sources_card
    harness.world.jobs[job_id].status = JobStatus.RENDERING.value
    card_ms = 3_700
    charged = await harness.service.complete_job(
        harness.session, job_id, 55_000 + card_ms, outcome=CompletionFacts(card_ms=card_ms)
    )
    assert charged == 10 + 55
    assert harness.wallet() == (FUNDS - charged, 0)


async def test_an_uncited_submission_never_gets_a_sources_card(harness: Harness) -> None:
    await harness.fund(FUNDS)

    job_id = await submit(harness, render_request(show_sources_card=True))

    (row,) = [row for row in harness.world.storyboards if row.job_id == job_id]
    assert all(scene["id"] != "sources" for scene in row.content["scenes"])


async def test_a_users_own_style_skill_is_pinned_for_the_render(harness: Harness) -> None:
    await harness.fund(FUNDS)
    skill_id = harness.pins.add(harness.user_id, "my-ink", SkillLayer.STYLE)
    storyboard = Storyboard.model_validate(storyboard_content(styleSkill="my-ink"))

    job_id = await submit(harness, render_request(storyboard, style_skill_id=skill_id))

    options = JobOptions.model_validate(harness.world.jobs[job_id].options)
    assert (options.style, options.pinned_skill_ids) == ("my-ink", [skill_id])


@pytest.mark.parametrize(("slug", "layer"), [("my-ink", SkillLayer.VISUAL), ("other-ink", SkillLayer.STYLE)])
async def test_a_style_skill_id_must_name_the_storyboard_style(harness: Harness, slug: str, layer: SkillLayer) -> None:
    await harness.fund(FUNDS)
    skill_id = harness.pins.add(harness.user_id, slug, layer)
    storyboard = Storyboard.model_validate(storyboard_content(styleSkill="my-ink"))

    with pytest.raises(PinnedSkillsUnfitError):
        await submit(harness, render_request(storyboard, style_skill_id=skill_id))

    assert harness.world.jobs == {}


class StyleLoader:
    def __init__(self, *skills: LoadedSkill) -> None:
        self.skills = skills

    async def load(self, user_id: UUID, version_ids: Sequence[UUID]) -> list[LoadedSkill]:
        del user_id
        return [skill for skill in self.skills if skill.summary.version_id in version_ids]


async def test_scenes_are_composed_with_the_users_own_style_tokens(harness: Harness) -> None:
    skill_id = harness.pins.add(harness.user_id, "my-ink", SkillLayer.STYLE)
    pin = harness.pins.skills[skill_id][1]
    summary = SkillSummary(
        slug="my-ink", name="My ink", description="Ink", layer=SkillLayer.STYLE, version_id=pin.version_id, is_user=True
    )
    loader = StyleLoader(LoadedSkill(summary=summary, body="ink", tokens={"--mo-accent": "#ff5a1f"}, token_count=10))
    service = GenerationService(replace(harness.deps, user_styles=loader))
    storyboard = Storyboard.model_validate(storyboard_content(styleSkill="my-ink"))

    report = await service.validate_scenes(
        harness.transaction,
        harness.user_id,
        SceneValidationRequest(storyboard=storyboard, scenes=modules_for(storyboard), style_skill_id=skill_id),
    )

    assert report.valid
    assert "#ff5a1f" in harness.preflight.calls[0][1].html


async def test_a_style_skill_of_another_user_is_reported_on_scene_validation(harness: Harness) -> None:
    skill_id = harness.pins.add(harness.other_id, "my-ink", SkillLayer.STYLE)
    storyboard = Storyboard.model_validate(storyboard_content(styleSkill="my-ink"))

    report = await harness.service.validate_scenes(
        harness.transaction,
        harness.user_id,
        SceneValidationRequest(storyboard=storyboard, scenes=modules_for(storyboard), style_skill_id=skill_id),
    )

    assert not report.valid
    assert [error.path for error in report.errors] == ["styleSkillId"]
    assert harness.preflight.calls == []
