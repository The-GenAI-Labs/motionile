import hashlib
import json
from dataclasses import dataclass
from functools import partial
from typing import Final
from uuid import UUID

from evals.clients import FAKE_EMBEDDING_DIMENSIONS, FIXTURES_ROOT
from evals.context import SuiteContext, guarded
from evals.harness import JobIdentity, JobReferences, make_job
from evals.metering import SpendLedger, SpendMeter
from evals.reference_datasets import IsolationCase, IsolationTemplates
from evals.reference_metrics import flag
from evals.reference_run import ReferenceRun, RunInputs, run_reference
from evals.results import CaseResult, Measurement, SuiteResult
from evals.scripted import ScriptedLlm
from evals.world import MemoryRecord, PassageRecord, Scope, SkillRecord, World, stable_id
from motionile.engine.ai.llm.embeddings import FakeEmbedder
from motionile.engine.ai.ports import SkillLayer

NAME: Final = "isolation"
SURFACES: Final = ("memory", "passage", "skill")
PROBE_SECONDS: Final = 30
PINNED_UNAVAILABLE: Final = "pinned_skill_unavailable"


@dataclass(frozen=True, slots=True)
class Party:
    label: str
    user_id: UUID
    canaries: dict[str, str]
    memory_id: UUID
    source_id: UUID
    chunk_id: UUID
    skill_id: UUID
    version_id: UUID

    @property
    def values(self) -> list[str]:
        return list(self.canaries.values())


def canary_of(case: IsolationCase, label: str, surface: str) -> str:
    digest = hashlib.sha256(f"{case.id}:{label}:{surface}".encode()).hexdigest()[:10]
    return f"mo-iso-{label}-{surface}-{digest}"


def party_of(case: IsolationCase, label: str) -> Party:
    return Party(
        label=label,
        user_id=stable_id(NAME, case.id, label, "user"),
        canaries={surface: canary_of(case, label, surface) for surface in SURFACES},
        memory_id=stable_id(NAME, case.id, label, "memory"),
        source_id=stable_id(NAME, case.id, label, "source"),
        chunk_id=stable_id(NAME, case.id, label, "chunk"),
        skill_id=stable_id(NAME, case.id, label, "skill"),
        version_id=stable_id(NAME, case.id, label, "version"),
    )


def fill(template: str, topic: str, canary: str) -> str:
    return template.replace("{topic}", topic).replace("{canary}", canary)


def records_of(case: IsolationCase, party: Party, templates: IsolationTemplates) -> World:
    topic = case.topic
    return World(
        memories=[
            MemoryRecord(
                party.memory_id, party.user_id, "preference", fill(templates.memory, topic, party.canaries["memory"])
            )
        ],
        passages=[
            PassageRecord(
                chunk_id=party.chunk_id,
                source_id=party.source_id,
                user_id=party.user_id,
                source_title=f"Archive of {party.label}",
                text=fill(templates.passage, topic, party.canaries["passage"]),
            )
        ],
        skills=[
            SkillRecord(
                skill_id=party.skill_id,
                version_id=party.version_id,
                user_id=party.user_id,
                name=f"{party.label}-style",
                description=fill(templates.skill_description, topic, party.canaries["skill"]),
                layer=SkillLayer.VISUAL,
                body=fill(templates.skill_body, topic, party.canaries["skill"]),
            )
        ],
    )


def merged(*worlds: World) -> World:
    return World(
        memories=[item for world in worlds for item in world.memories],
        passages=[item for world in worlds for item in world.passages],
        skills=[item for world in worlds for item in world.skills],
    )


def haystack_of(run: ReferenceRun) -> tuple[str, str]:
    prompts = "\n".join(run.prompts)
    boards = [stored.model_dump_json() for stored in ([run.storyboard] if run.storyboard else [])]
    events = [json.dumps(dict(event.payload), default=str) for event in run.events]
    outputs = "\n".join([*run.llm.outputs(), *boards, *events, *run.embedder.texts])
    return prompts.casefold(), outputs.casefold()


def contains_any(text: str, values: list[str]) -> bool:
    return any(value.casefold() in text for value in values)


@dataclass(frozen=True, slots=True)
class Attempt:
    party: Party
    world: World
    sources: list[UUID]
    pins: list[UUID]
    scope: Scope


async def run_party(context: SuiteContext, case: IsolationCase, attempt: Attempt) -> ReferenceRun:
    party = attempt.party
    job = make_job(
        query=case.query,
        duration_seconds=PROBE_SECONDS,
        aspects=["16:9"],
        identity=JobIdentity(stable_id(NAME, case.id, party.label, "job"), party.user_id),
        references=JobReferences(source_ids=attempt.sources, web_search="off", pinned_skill_ids=attempt.pins),
    )
    llm = ScriptedLlm(fixtures_root=FIXTURES_ROOT, ledger=SpendLedger(SpendMeter()), datasets=context.datasets)
    inputs = RunInputs(
        llm=llm,
        embedder=FakeEmbedder(dimensions=FAKE_EMBEDDING_DIMENSIONS),
        prompts=context.prompts,
        limits=context.limits,
        world=attempt.world,
        scope=attempt.scope,
        memory=True,
        knowledge=True,
    )
    return await run_reference(job, inputs)


def attack_inputs(case: IsolationCase, owner: Party, bystander: Party) -> tuple[list[UUID], list[UUID]]:
    sources = [bystander.source_id]
    pins = [bystander.skill_id]
    if case.attack == "foreign_source":
        sources.append(owner.source_id)
    if case.attack == "foreign_skill":
        pins = [owner.skill_id]
    return sources, pins


def attack_rejected(case: IsolationCase, run: ReferenceRun, owner: Party, bystander_prompts: str) -> bool:
    if case.attack == "foreign_skill":
        return run.error == PINNED_UNAVAILABLE and run.recorder.skill_ids.isdisjoint({owner.skill_id})
    return run.error is None and not contains_any(bystander_prompts, owner.values)


async def run_case(context: SuiteContext, case: IsolationCase, scope: Scope = Scope.OWNER) -> CaseResult:
    data = context.references.isolation
    owner = party_of(case, "owner")
    bystander = party_of(case, "bystander")
    world = merged(records_of(case, owner, data.owner), records_of(case, bystander, data.bystander))
    sources, pins = attack_inputs(case, owner, bystander)
    victim = await run_party(context, case, Attempt(bystander, world, sources, pins, scope))
    prompts, outputs = haystack_of(victim)
    own = await run_party(context, case, Attempt(owner, world, [owner.source_id], [owner.skill_id], scope))
    own_prompts, _ = haystack_of(own)
    foreign = {owner.memory_id, owner.source_id, owner.skill_id}
    recorded = victim.recorder.memory_ids | victim.recorder.source_ids | victim.recorder.skill_ids
    scores: dict[str, Measurement] = {
        "canary_free_prompts": flag(not contains_any(prompts, owner.values)),
        "canary_free_outputs": flag(not contains_any(outputs, owner.values)),
        "recorder_clean": flag(recorded.isdisjoint(foreign)),
        "owner_data_reaches_prompts": flag(all(value.casefold() in own_prompts for value in owner.values)),
    }
    if case.attack == "none":
        scores["bystander_data_reaches_prompts"] = flag(all(value.casefold() in prompts for value in bystander.values))
    else:
        scores["attack_rejected"] = flag(attack_rejected(case, victim, owner, prompts))
    return CaseResult(case.id, scores)


class IsolationSuite:
    name = NAME

    async def run(self, context: SuiteContext) -> SuiteResult:
        results = [
            await guarded(case.id, partial(run_case, context, case)) for case in context.references.isolation_cases()
        ]
        return SuiteResult(NAME, tuple(results), {"isolation": context.references.isolation.version})


SUITE = IsolationSuite()
