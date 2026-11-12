from dataclasses import replace
from uuid import uuid4

import pytest
from tests.fakes.references import StaticPins, StaticUserSkills, user_summary
from tests.fakes.skills import InMemorySkillCatalog
from tests.unit.engine.ai.skills.support import choice, job, library, selection
from tests.unit.engine.ai.support import ScriptedClient, StaticPrompts, call_context

from motionile.engine.ai.llm.embeddings import FakeEmbedder
from motionile.engine.ai.llm.models import ModelOutputInvalidError
from motionile.engine.ai.llm.outputs import SkillSelection
from motionile.engine.ai.ports import JobSnapshot, SelectedSkills, SkillLayer
from motionile.engine.ai.skills import (
    FormatUnavailableError,
    LibrarySkillRouter,
    PinnedSkill,
    PinnedSkillsUnfitError,
)
from motionile.engine.ai.skills.selection import PINNED_REASON, REQUESTED_FORMAT_REASON, plan_pins

BUDGET = 12_000
TOKENS = {document.slug: document.token_count for document in library()}


def typed(snapshot: JobSnapshot, video_type: str, *pins: PinnedSkill) -> JobSnapshot:
    changes: dict[str, object] = {"video_type": video_type, "pinned_skill_ids": [pin.skill_id for pin in pins]}
    return replace(snapshot, options=snapshot.options.with_changes(changes))


async def catalog_for(unavailable: set[str] | None = None) -> InMemorySkillCatalog:
    built = await InMemorySkillCatalog.build(library(), FakeEmbedder(), call_context())
    built.unavailable.update(unavailable or set())
    return built


async def route(
    snapshot: JobSnapshot,
    *script: SkillSelection | Exception,
    catalog: InMemorySkillCatalog | None = None,
    users: StaticUserSkills | None = None,
    pins: StaticPins | None = None,
    budget: int = BUDGET,
) -> tuple[SelectedSkills, ScriptedClient, InMemorySkillCatalog]:
    resolved = catalog or await catalog_for()
    client = ScriptedClient(*script)
    router = LibrarySkillRouter(resolved, FakeEmbedder(), client, StaticPrompts(), user_skills=users, pins=pins)
    return await router.select(snapshot, call_context(), token_budget=budget), client, resolved


async def system_pin(slug: str) -> PinnedSkill:
    (summary,) = await (await catalog_for()).by_slugs([slug])
    skill_id = uuid4()
    return PinnedSkill(skill_id, False, replace(summary, skill_id=skill_id))


async def test_the_format_skill_comes_from_the_video_type_and_not_from_the_model() -> None:
    snapshot = typed(job("Advertise our cold brew kit"), "promo-ad")

    selected, client, catalog = await route(snapshot, selection("minimal-dark", ["kinetic-typography"]))

    assert selected.format_skill is not None
    assert selected.format_skill.summary.slug == "promo-ad"
    assert selected.format_skill.summary.layer is SkillLayer.FORMAT
    assert selected.reasons["promo-ad"] == REQUESTED_FORMAT_REASON
    assert [skill.summary.slug for skill in selected.all][:2] == ["minimal-dark", "promo-ad"]
    assert catalog.by_slugs_calls == [("minimal-dark", "promo-ad")]
    assert SkillLayer.FORMAT not in {layer for layer, _ in catalog.nearest_calls}
    context = str(client.calls[0].user_blocks[0])
    assert "fixed by the job and not chosen by you: promo-ad" in context
    assert "Candidates, Format layer" not in context
    assert "- promo-ad |" not in context


async def test_a_format_slug_the_model_offers_as_a_visual_or_domain_skill_is_dropped() -> None:
    snapshot = typed(job(hints=["flow-diagram"]), "tutorial-how-to")
    answer = SkillSelection(
        style=choice("minimal-dark"),
        visual=[choice("promo-ad"), choice("flow-diagram")],
        domain=[choice("quote-card")],
    )

    selected, _, _ = await route(snapshot, answer)

    assert [skill.summary.slug for skill in selected.visual] == ["flow-diagram"]
    assert selected.domain == ()
    assert selected.format_skill is not None
    assert selected.format_skill.summary.slug == "tutorial-how-to"


async def test_the_fallback_keeps_the_requested_format() -> None:
    selected, _, _ = await route(typed(job(), "data-story"), ModelOutputInvalidError())

    assert selected.format_skill is not None
    assert selected.format_skill.summary.slug == "data-story"


async def test_an_unavailable_video_type_fails_with_a_typed_error() -> None:
    with pytest.raises(FormatUnavailableError) as raised:
        await route(typed(job(), "promo-ad"), selection("minimal-dark"), catalog=await catalog_for({"promo-ad"}))

    assert raised.value.video_type == "promo-ad"
    assert raised.value.code == "format_unavailable"


async def test_an_unseeded_default_format_keeps_the_legacy_explainer_behaviour() -> None:
    selected, _, _ = await route(job(), selection("minimal-dark"), catalog=await catalog_for({"educational-explainer"}))

    assert selected.format_skill is None
    assert [skill.summary.slug for skill in selected.all] == ["minimal-dark"]


async def test_the_format_is_a_fixed_cost_like_the_style() -> None:
    snapshot = typed(job(hints=["flow-diagram"]), "promo-ad")

    selected, client, _ = await route(snapshot, selection("minimal-dark", ["flow-diagram"]), budget=0)

    assert selected.format_skill is not None
    assert selected.visual == ()
    remaining = max(0 - TOKENS["minimal-dark"] - TOKENS["promo-ad"], 0)
    assert f"Token budget: {remaining} tokens in total for the skills you add" in str(client.calls[0].user_blocks[0])


async def test_a_pinned_user_format_replaces_the_system_format() -> None:
    users = StaticUserSkills.of(user_summary("our-promo", SkillLayer.FORMAT, tokens=300))
    skill_id = users.id_of("our-promo")
    summary = next(summary for _, summary, _ in users.skills if summary.slug == "our-promo")
    pin = PinnedSkill(skill_id, True, replace(summary, skill_id=skill_id))
    snapshot = typed(job(), "promo-ad", pin)

    selected, _, catalog = await route(snapshot, selection("minimal-dark"), users=users, pins=StaticPins(pin))

    assert selected.format_skill is not None
    assert selected.format_skill.summary.slug == "our-promo"
    assert selected.format_skill.summary.is_user is True
    assert selected.reasons["our-promo"] == PINNED_REASON
    assert "our-promo" in selected.pinned
    assert all("promo-ad" not in load for load in catalog.load_calls)
    assert [skill.summary.slug for skill in selected.user] == ["our-promo"]
    assert {layer for _, layer, _ in users.candidate_calls} == {SkillLayer.STYLE, SkillLayer.VISUAL, SkillLayer.DOMAIN}


async def test_a_pinned_system_format_must_be_the_requested_video_type() -> None:
    pin = await system_pin("promo-ad")

    with pytest.raises(PinnedSkillsUnfitError) as raised:
        await route(typed(job(), "event-invite", pin), selection("minimal-dark"), pins=StaticPins(pin))

    assert raised.value.reason == "pin_format_conflict"


async def test_two_pinned_formats_are_unfit() -> None:
    first = PinnedSkill(uuid4(), True, user_summary("one", SkillLayer.FORMAT))
    second = PinnedSkill(uuid4(), True, user_summary("two", SkillLayer.FORMAT))

    with pytest.raises(PinnedSkillsUnfitError) as raised:
        plan_pins([first, second], "minimal-dark", "promo-ad")

    assert raised.value.reason == "pin_format_limit"


def test_a_user_format_pin_is_planned_beside_the_other_pins() -> None:
    visual = PinnedSkill(uuid4(), True, user_summary("calm", SkillLayer.VISUAL, tokens=100))
    form = PinnedSkill(uuid4(), True, user_summary("mine", SkillLayer.FORMAT, tokens=400))

    plan = plan_pins([visual, form], "minimal-dark", "promo-ad")

    assert plan.format_pin == form
    assert plan.visual == (visual,)
    assert plan.tokens == 100
    assert plan.all == (form, visual)
