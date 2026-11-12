from collections.abc import Mapping, Sequence
from typing import Final
from uuid import UUID

from motionile.engine.ai.graphs.deps import PipelineDependencies
from motionile.engine.ai.graphs.errors import PipelineErrorCode, pipeline_error
from motionile.engine.ai.graphs.state import PipelineState
from motionile.engine.ai.job_options import JobOptions
from motionile.engine.ai.llm.metadata import CallMetadataKey, join_aspects
from motionile.engine.ai.ports import JobSnapshot, LoadedSkill, SelectedSkills, SkillLayer
from motionile.engine.ai.prompts.delimit import DataBoundary, delimit
from motionile.engine.ai.prompts.loader import runtime_reference_for
from motionile.engine.ai.prompts.render import render_active
from motionile.engine.ai.skills.loader import shipped_system_skills
from motionile.engine.ai.skills.selection import as_user_skill

PLANNER_KEY: Final = "planner.storyboard"
CRITIC_KEY: Final = "critic.storyboard"
SCENE_KEY: Final = "scene.module"
REPAIR_KEY: Final = "repair.scene"
REVIEW_KEY: Final = "review.vision"
RUNTIME_REFERENCE_VARIABLE: Final = "runtime_reference"
MAX_TOPIC_METADATA_CHARS: Final = 200


def skill_block(skill: LoadedSkill) -> str:
    return f"# Skill: {skill.summary.name}\n\n{skill.body}"


def user_skill_blocks(skills: Sequence[LoadedSkill], boundary: DataBoundary) -> list[str]:
    return [
        delimit("user_skill", skill.body, boundary=boundary, attributes={"name": skill.summary.name})
        for skill in skills
        if skill.summary.is_user
    ]


async def system_blocks(
    deps: PipelineDependencies, key: str, skills: Sequence[LoadedSkill] = (), variables: Mapping[str, str] | None = None
) -> list[str]:
    prompt = await deps.prompts.active(key)
    return [render_active(prompt, variables), *(skill_block(skill) for skill in skills if not skill.summary.is_user)]


def system_skill_blocks(*, runtime_one_two: bool) -> list[str]:
    if not runtime_one_two:
        return []
    return [f"# Skill: {skill.name}\n\n{skill.body}" for skill in shipped_system_skills()]


async def code_system_blocks(
    deps: PipelineDependencies, key: str, skills: Sequence[LoadedSkill], *, runtime_one_two: bool = False
) -> list[str]:
    reference = runtime_reference_for(runtime_one_two=runtime_one_two)
    prompt, *routed = await system_blocks(deps, key, skills, {RUNTIME_REFERENCE_VARIABLE: reference})
    return [prompt, *system_skill_blocks(runtime_one_two=runtime_one_two), *routed]


async def load_selected(deps: PipelineDependencies, state: PipelineState, user_id: UUID) -> SelectedSkills:
    slugs = state.get("skills", [])
    users = state.get("user_skills", {})
    loaded = {skill.summary.slug: skill for skill in await deps.catalog.load([s for s in slugs if s not in users])}
    if users and deps.user_skills is not None:
        versions = [UUID(version_id) for version_id in users.values()]
        for skill in await deps.user_skills.load(user_id, versions):
            loaded[skill.summary.slug] = as_user_skill(skill, None)
    pinned = state.get("pinned_skills", [])
    if any(slug not in loaded for slug in pinned):
        raise pipeline_error(PipelineErrorCode.PINNED_SKILL_UNAVAILABLE)
    ordered = [loaded[slug] for slug in slugs if slug in loaded]
    by_layer = {layer: tuple(skill for skill in ordered if skill.summary.layer is layer) for layer in SkillLayer}
    if not by_layer[SkillLayer.STYLE]:
        raise pipeline_error(PipelineErrorCode.NO_STYLE_SKILL)
    return SelectedSkills(
        style=by_layer[SkillLayer.STYLE][0],
        visual=by_layer[SkillLayer.VISUAL],
        domain=by_layer[SkillLayer.DOMAIN],
        reasons={},
        pinned=frozenset(pinned),
        format_skill=by_layer[SkillLayer.FORMAT][0] if by_layer[SkillLayer.FORMAT] else None,
    )


def plan_metadata(job: JobSnapshot) -> dict[str, str]:
    options: JobOptions = job.options
    topic = job.topic.title if job.topic is not None else job.query[:MAX_TOPIC_METADATA_CHARS]
    metadata = {
        CallMetadataKey.DURATION_MS.value: str(options.target_duration_ms),
        CallMetadataKey.ASPECTS.value: join_aspects(list(options.aspects)),
        CallMetadataKey.LANGUAGE.value: options.language,
        CallMetadataKey.STYLE.value: options.style,
    }
    if topic:
        metadata[CallMetadataKey.TOPIC.value] = topic
    return metadata


def scene_metadata(scene_id: str) -> dict[str, str]:
    return {CallMetadataKey.SCENE_ID.value: scene_id}
