from typing import Final

from pydantic import JsonValue

from motionile.engine.ai.context import (
    ReferenceMaterial,
    builtin_providers,
    collect_reference,
    gather_sections,
    render_sections,
)
from motionile.engine.ai.graphs.deps import PipelineDependencies
from motionile.engine.ai.graphs.errors import PipelineErrorCode, pipeline_error
from motionile.engine.ai.graphs.events import EventType, emit
from motionile.engine.ai.graphs.stages import Stage
from motionile.engine.ai.graphs.state import PipelineState
from motionile.engine.ai.nodes.common import call_context, job_id_of, stage_scope
from motionile.engine.ai.nodes.styles import tokens_of_skill
from motionile.engine.ai.ports import JobSnapshot, SelectedSkills, SkillUse
from motionile.engine.ai.references.ports import IsolationViolationError
from motionile.engine.ai.references.web import effective_mode
from motionile.engine.ai.skills.errors import (
    FormatUnavailableError,
    NoStyleSkillError,
    PinnedSkillsUnfitError,
    PinnedSkillUnavailableError,
)

MAX_EVENT_IDS: Final = 50


def skill_uses(selected: SelectedSkills) -> list[SkillUse]:
    return [
        SkillUse(
            version_id=skill.summary.version_id,
            skill_id=skill.summary.skill_id,
            slug=skill.summary.slug,
            pinned=selected.is_pinned(skill),
            user=skill.summary.is_user,
        )
        for skill in selected.all
    ]


def id_list(values: tuple[object, ...]) -> list[JsonValue]:
    return [str(value) for value in values[:MAX_EVENT_IDS]]


def skills_payload(selected: SelectedSkills) -> dict[str, JsonValue]:
    payload: dict[str, JsonValue] = {"skills": [skill.summary.slug for skill in selected.all]}
    if selected.pinned:
        payload["pinnedSkills"] = [skill.summary.slug for skill in selected.all if selected.is_pinned(skill)]
    if selected.user:
        payload["userSkills"] = [skill.summary.slug for skill in selected.user]
    return payload


def reference_payload(job: JobSnapshot, reference: ReferenceMaterial) -> dict[str, JsonValue]:
    payload: dict[str, JsonValue] = {}
    memory = reference.contribution("memory")
    if memory is not None:
        payload.update(
            {"memoryIds": id_list(memory.memory_ids), "memoryCount": memory.count, "memoryTokens": memory.tokens}
        )
    knowledge = reference.contribution("knowledge")
    if knowledge is not None:
        payload.update(
            {
                "chunkIds": id_list(knowledge.chunk_ids),
                "chunkCount": knowledge.count,
                "referenceTokens": knowledge.tokens,
                "sourceIds": id_list(tuple(source.source_id for source in reference.sources)),
            }
        )
    web = reference.contribution("web")
    if web is not None:
        payload.update(
            {
                "webMode": effective_mode(job),
                "webDecision": web.web_decision,
                "webSearched": web.web_searched,
                "webSourceIds": id_list(tuple(source.source_id for source in web.sources)),
            }
        )
    return payload


async def route_skills(deps: PipelineDependencies, job: JobSnapshot, reference: ReferenceMaterial) -> SelectedSkills:
    memory = [reference.memory_block] if reference.memory_block else []
    try:
        return await deps.skill_router.select(
            job,
            call_context(job, Stage.CONTEXT, "context:route"),
            token_budget=deps.config.skill_token_budget,
            reference_blocks=memory,
        )
    except NoStyleSkillError:
        raise pipeline_error(PipelineErrorCode.NO_STYLE_SKILL) from None
    except PinnedSkillUnavailableError:
        raise pipeline_error(PipelineErrorCode.PINNED_SKILL_UNAVAILABLE) from None
    except PinnedSkillsUnfitError as error:
        raise pipeline_error(PipelineErrorCode.PINNED_SKILLS_UNFIT, error.reason) from None
    except FormatUnavailableError as error:
        raise pipeline_error(PipelineErrorCode.FORMAT_UNAVAILABLE, error.video_type) from None


async def brand_state(deps: PipelineDependencies, job: JobSnapshot) -> dict[str, JsonValue] | None:
    if deps.brand is None or job.options.brand_profile_id is None:
        return None
    brand = await deps.brand.resolve(job)
    return brand.model_dump(mode="json", by_alias=True) if brand is not None else None


async def run_context(deps: PipelineDependencies, state: PipelineState) -> PipelineState:
    job_id = job_id_of(state)
    async with stage_scope(deps, job_id, Stage.CONTEXT):
        job = await deps.store.snapshot(job_id)
        try:
            sections = await gather_sections((*builtin_providers(), *deps.providers), job)
        except IsolationViolationError:
            raise pipeline_error(PipelineErrorCode.CONTEXT_ISOLATION_VIOLATION) from None
        reference = collect_reference(sections)
        selected = await route_skills(deps, job, reference)
        style = selected.style.summary.slug
        tokens = tokens_of_skill(selected.style)
        if style != job.options.style or tokens is None:
            raise pipeline_error(PipelineErrorCode.NO_STYLE_SKILL)
        if deps.recorder is not None:
            await deps.recorder.record(
                job_id, memories=reference.memory_ids, sources=reference.sources, skills=skill_uses(selected)
            )
        payload = {**skills_payload(selected), **reference_payload(job, reference)}
        await emit(deps, job_id, EventType.CONTEXT_READY, Stage.CONTEXT, payload)
        return {
            "skills": [skill.summary.slug for skill in selected.all],
            "user_skills": {skill.summary.slug: str(skill.summary.version_id) for skill in selected.user},
            "pinned_skills": [skill.summary.slug for skill in selected.all if selected.is_pinned(skill)],
            "style_tokens": dict(tokens.properties),
            "context_text": render_sections(sections),
            "memory_ids": [str(memory_id) for memory_id in reference.memory_ids],
            "chunk_ids": [str(chunk_id) for chunk_id in reference.chunk_ids],
            "brand": await brand_state(deps, job),
        }
