from collections.abc import Sequence
from dataclasses import replace
from uuid import UUID, uuid4

import pytest
from tests.unit.modules.skills.user_support import CONTEXT, USER, UserHarness, draft, make_user_harness

from motionile.engine.ai.ports import SkillLayer
from motionile.modules.skills.prompt_text import assemble_text
from motionile.modules.skills.user_catalog import (
    PinFailure,
    PinFailureCode,
    PinValidation,
    UserSkillCatalog,
    evaluate_pins,
)
from motionile.modules.skills.user_domain import LOAD_CHARACTER_CAP
from motionile.modules.skills.user_repository import PinRow

BUDGET = 12_000


def row_of(layer: str = "visual", *, system: bool = False, body_length: int = 4_000, file_chars: int = 0) -> PinRow:
    return PinRow(uuid4(), "mine", layer, True, uuid4(), "passed", body_length, file_chars, system)


def evaluate(rows: Sequence[PinRow], budget: int = BUDGET, ids: Sequence[UUID] | None = None) -> PinValidation:
    return evaluate_pins({row.skill_id: row for row in rows}, ids or [row.skill_id for row in rows], budget)


def failure_of(result: PinValidation) -> PinFailure:
    assert result.failure is not None
    return result.failure


def test_a_fitting_set_of_user_and_system_pins_resolves_with_its_token_total() -> None:
    result = evaluate([row_of("style"), row_of("visual"), row_of("visual", system=True), row_of("domain", system=True)])

    assert result.ok
    assert [(pin.layer.value, pin.is_user) for pin in result.pins] == [
        ("style", True),
        ("visual", True),
        ("visual", False),
        ("domain", False),
    ]
    assert result.total_tokens == 4 * 1_000


def test_an_unknown_id_fails_the_same_way_whoever_owns_it() -> None:
    assert failure_of(evaluate([], ids=[uuid4()])).code is PinFailureCode.NOT_FOUND


def test_a_disabled_skill_is_reported_as_disabled() -> None:
    assert failure_of(evaluate([replace(row_of(), is_enabled=False)])).code is PinFailureCode.DISABLED


def test_a_skill_without_a_passed_current_version_is_not_ready() -> None:
    for row in (replace(row_of(), version_id=None, scan_status=None), replace(row_of(), scan_status="flagged")):
        failure = failure_of(evaluate([row]))
        assert failure.code is PinFailureCode.NOT_READY
        assert failure.skill_id == row.skill_id


def test_a_system_style_skill_cannot_be_pinned_because_the_style_option_covers_it() -> None:
    assert failure_of(evaluate([row_of("style", system=True)])).code is PinFailureCode.SYSTEM_STYLE


def test_layer_limits_count_user_and_system_pins_together() -> None:
    visual = [row_of("visual"), row_of("visual"), row_of("visual", system=True), row_of("visual", system=True)]
    domain = [row_of("domain"), row_of("domain", system=True), row_of("domain", system=True)]
    style = [row_of("style"), row_of("style")]

    assert failure_of(evaluate(visual)).code is PinFailureCode.VISUAL_LIMIT
    assert failure_of(evaluate(domain)).code is PinFailureCode.DOMAIN_LIMIT
    assert failure_of(evaluate(style)).code is PinFailureCode.STYLE_LIMIT
    assert evaluate(visual[:3]).ok


def test_the_token_budget_covers_all_pins_together() -> None:
    rows = [row_of("visual", body_length=20_000), row_of("domain", body_length=20_000)]

    assert failure_of(evaluate(rows, budget=9_999)).code is PinFailureCode.BUDGET_EXCEEDED
    assert evaluate(rows, budget=10_000).ok


def test_reference_files_count_toward_the_cost_up_to_the_load_cap() -> None:
    result = evaluate([row_of(body_length=10_000, file_chars=500_000)])

    assert result.total_tokens == LOAD_CHARACTER_CAP // 4


def test_a_repeated_id_is_refused() -> None:
    row = row_of()

    assert failure_of(evaluate([row], ids=[row.skill_id, row.skill_id])).code is PinFailureCode.DUPLICATE


def test_reference_text_is_added_after_the_body_and_stops_at_the_character_cap() -> None:
    files = [("a.md", "A" * 100), ("b.md", "B" * LOAD_CHARACTER_CAP), ("c.md", "C" * 100)]

    text = assemble_text("Body text.\n", files)

    assert text.startswith("Body text.\n\n## Reference file a.md")
    assert "B" * 10 not in text
    assert "## Reference file c.md" in text
    assert len(text) <= LOAD_CHARACTER_CAP + 1


async def ready_skill(harness: UserHarness, name: str, layer: str) -> UUID:
    skill_id = await harness.create(draft(name, layer=layer))
    await harness.scan_all()
    return skill_id


async def test_candidates_by_ids_and_load_only_return_the_owners_enabled_passed_skills(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = make_user_harness(monkeypatch)
    catalog = UserSkillCatalog(harness.world.transaction, harness.world.storage, harness.world.store)
    await ready_skill(harness, "visual-one", "visual")
    domain_id = await ready_skill(harness, "domain-one", "domain")
    stranger = uuid4()
    await harness.create(draft("foreign-skill"), stranger)
    await harness.scan_all()
    embedding = harness.world.embeddings[next(iter(harness.world.embeddings))][0]

    near = await catalog.candidates(USER, SkillLayer.VISUAL, embedding, 5)
    by_id = await catalog.by_ids(USER, [domain_id, uuid4()])
    foreign = await catalog.candidates(stranger, SkillLayer.VISUAL, embedding, 5)

    assert [item.summary.slug for item in near] == ["visual-one"]
    assert [item.summary.slug for item in by_id] == ["domain-one"]
    assert [item.summary.slug for item in foreign] == ["foreign-skill"]
    loaded = await catalog.load(USER, [near[0].summary.version_id, by_id[0].summary.version_id])
    assert {item.summary.slug for item in loaded} == {"visual-one", "domain-one"}
    assert await catalog.load(stranger, [near[0].summary.version_id]) == []
    await harness.service.set_enabled(USER, domain_id, False, CONTEXT)
    assert await catalog.by_ids(USER, [domain_id]) == []
