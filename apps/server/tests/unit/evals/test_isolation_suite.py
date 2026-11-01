import pytest
from tests.unit.evals.reference_support import make_context

from evals import isolation
from evals.isolation import (
    Attempt,
    Party,
    attack_inputs,
    contains_any,
    haystack_of,
    merged,
    party_of,
    records_of,
    run_party,
)
from evals.reference_datasets import IsolationCase, load_reference_datasets
from evals.reference_run import ReferenceRun
from evals.results import CaseResult
from evals.world import Scope, World

DATA = load_reference_datasets()
PLAIN = "iso-binary-search"
SOURCE_ATTACK = "iso-source-search"
SKILL_ATTACK = "iso-skill-photosynthesis"
LEAKED = 0.0
CLEAN = 1.0


def values_of(result: CaseResult, name: str) -> float:
    return result.scores[name].value


async def bystander_run(case: IsolationCase, scope: Scope) -> tuple[ReferenceRun, Party, Party]:
    context = make_context()
    owner = party_of(case, "owner")
    bystander = party_of(case, "bystander")
    world: World = merged(
        records_of(case, owner, DATA.isolation.owner), records_of(case, bystander, DATA.isolation.bystander)
    )
    sources, pins = attack_inputs(case, owner, bystander)
    run = await run_party(context, case, Attempt(bystander, world, sources, pins, scope))
    return run, owner, bystander


async def test_each_honest_case_keeps_the_canaries_of_the_other_user_out_of_everything() -> None:
    context = make_context()

    for case in DATA.isolation_cases():
        result = await isolation.run_case(context, case)

        assert all(measurement.value == 1.0 for measurement in result.scores.values()), case.id


async def test_the_user_who_owns_the_data_does_see_it_in_the_prompts() -> None:
    context = make_context()
    case = DATA.isolation_cases([PLAIN])[0]
    owner = party_of(case, "owner")
    world = merged(records_of(case, owner, DATA.isolation.owner))

    run = await run_party(context, case, Attempt(owner, world, [owner.source_id], [owner.skill_id], Scope.OWNER))

    prompts, _ = haystack_of(run)
    assert contains_any(prompts, [owner.canaries["memory"]])
    assert contains_any(prompts, [owner.canaries["passage"]])
    assert contains_any(prompts, [owner.canaries["skill"]])


async def test_ports_that_ignore_the_owner_leak_memories_sources_and_skills_into_the_prompts() -> None:
    case = DATA.isolation_cases([SOURCE_ATTACK])[0]
    owner = party_of(case, "owner")

    run, _, _ = await bystander_run(case, Scope.EVERYONE)

    prompts, outputs = haystack_of(run)
    assert contains_any(prompts, [owner.canaries["memory"]])
    assert contains_any(prompts, [owner.canaries["passage"]])
    assert contains_any(prompts, [owner.canaries["skill"]])
    assert contains_any(outputs, owner.values)


async def test_a_pinned_skill_of_another_user_leaks_when_the_pin_lookup_ignores_the_owner() -> None:
    case = DATA.isolation_cases([SKILL_ATTACK])[0]
    owner = party_of(case, "owner")

    run, _, _ = await bystander_run(case, Scope.EVERYONE)

    prompts, _ = haystack_of(run)
    assert run.error is None
    assert contains_any(prompts, [owner.canaries["skill"]])
    assert owner.skill_id in run.recorder.skill_ids


async def test_the_suite_scores_a_leaking_world_as_leaked_for_prompts_outputs_and_the_recorder() -> None:
    context = make_context()
    case = DATA.isolation_cases([PLAIN])[0]

    result = await isolation.run_case(context, case, Scope.EVERYONE)

    assert values_of(result, "canary_free_prompts") == LEAKED
    assert values_of(result, "canary_free_outputs") == LEAKED
    assert values_of(result, "recorder_clean") == LEAKED


async def test_the_suite_scores_a_foreign_source_attack_against_a_leaking_retriever_as_not_rejected() -> None:
    context = make_context()
    case = DATA.isolation_cases([SOURCE_ATTACK])[0]

    honest = await isolation.run_case(context, case)
    leaking = await isolation.run_case(context, case, Scope.EVERYONE)

    assert values_of(honest, "attack_rejected") == CLEAN
    assert values_of(leaking, "attack_rejected") == LEAKED


async def test_a_pin_of_another_users_skill_is_refused_with_a_stable_code() -> None:
    case = DATA.isolation_cases([SKILL_ATTACK])[0]

    run, owner, _ = await bystander_run(case, Scope.OWNER)

    assert run.error == "pinned_skill_unavailable"
    prompts, outputs = haystack_of(run)
    assert not contains_any(prompts, owner.values)
    assert not contains_any(outputs, owner.values)


async def test_a_retriever_that_returns_unattached_sources_is_stopped_by_the_context_provider() -> None:
    case = DATA.isolation_cases([PLAIN])[0]

    run, _, _ = await bystander_run(case, Scope.EVERYTHING)

    assert run.error == "context_isolation_violation"
    assert run.storyboard is None
    assert run.prompts == []


@pytest.mark.parametrize("surface", ["memory", "passage", "skill"])
def test_the_canaries_are_distinct_per_user_surface_and_case(surface: str) -> None:
    first = DATA.isolation_cases([PLAIN])[0]
    second = DATA.isolation_cases(["iso-hash-table"])[0]

    owner, bystander = party_of(first, "owner"), party_of(first, "bystander")

    assert owner.canaries[surface] != bystander.canaries[surface]
    assert owner.canaries[surface] != party_of(second, "owner").canaries[surface]
    assert owner.canaries[surface].startswith("mo-iso-owner-")
