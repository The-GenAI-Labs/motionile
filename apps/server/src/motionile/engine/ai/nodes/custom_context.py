from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from pydantic import JsonValue

from motionile.engine.ai.context import collect_reference, gather_sections
from motionile.engine.ai.graphs.deps import PipelineDependencies
from motionile.engine.ai.graphs.errors import PipelineErrorCode, pipeline_error
from motionile.engine.ai.graphs.events import EventType, emit
from motionile.engine.ai.graphs.stages import Stage
from motionile.engine.ai.graphs.state import PipelineState
from motionile.engine.ai.nodes.common import job_id_of, stage_scope
from motionile.engine.ai.nodes.context import reference_payload
from motionile.engine.ai.nodes.styles import tokens_of_skill
from motionile.engine.ai.ports import ContextProvider, JobSnapshot, LoadedSkill, SkillLayer, SkillUse, SourceUse
from motionile.engine.ai.references.blocks import source_uses
from motionile.engine.ai.references.ports import IsolationViolationError, RetrievedPassages
from motionile.engine.ai.references.web import WEB_SECTION_TITLE
from motionile.engine.ai.storyboards import AnyStoryboard

WEB_ON: Final = "on"


@dataclass(frozen=True, slots=True)
class CustomStyle:
    skill: LoadedSkill
    tokens: dict[str, str]

    def use(self) -> SkillUse:
        summary = self.skill.summary
        return SkillUse(
            version_id=summary.version_id,
            skill_id=summary.skill_id,
            slug=summary.slug,
            pinned=True,
            user=summary.is_user,
        )


async def custom_style(deps: PipelineDependencies, job: JobSnapshot, slug: str) -> CustomStyle | None:
    pinned_ids = job.options.pinned_skill_ids
    if not pinned_ids:
        return None
    if deps.pinned_skills is None or deps.user_skills is None:
        raise pipeline_error(PipelineErrorCode.PINNED_SKILL_UNAVAILABLE)
    pins = [pin for pin in await deps.pinned_skills.resolve(job.user_id, pinned_ids) if pin.is_user]
    style = next((pin for pin in pins if pin.summary.layer is SkillLayer.STYLE and pin.summary.slug == slug), None)
    if style is None:
        raise pipeline_error(PipelineErrorCode.PINNED_SKILL_UNAVAILABLE)
    loaded = await deps.user_skills.load(job.user_id, [style.summary.version_id])
    skill = next((item for item in loaded if item.summary.slug == slug), None)
    tokens = tokens_of_skill(skill) if skill is not None else None
    if skill is None or tokens is None:
        raise pipeline_error(PipelineErrorCode.NO_STYLE_SKILL)
    return CustomStyle(skill=skill, tokens=dict(tokens.properties))


def web_providers(deps: PipelineDependencies, job: JobSnapshot) -> Sequence[ContextProvider]:
    if job.options.web_search != WEB_ON:
        return ()
    return [provider for provider in deps.providers if provider.name == WEB_SECTION_TITLE]


async def cited_passages(deps: PipelineDependencies, job: JobSnapshot, storyboard: AnyStoryboard) -> RetrievedPassages:
    cited = storyboard.cited_chunk_ids
    if not cited or deps.retriever is None:
        return RetrievedPassages()
    return await deps.retriever.passages_by_ids(job, cited)


def card_pages(sources: Sequence[SourceUse]) -> list[dict[str, str | None]]:
    return [{"title": source.title, "uri": source.uri} for source in sources]


async def run_custom_context(deps: PipelineDependencies, state: PipelineState) -> PipelineState:
    job_id = job_id_of(state)
    async with stage_scope(deps, job_id, Stage.CONTEXT):
        job = await deps.store.snapshot(job_id)
        approved = await deps.store.approved_storyboard(job_id)
        if approved is None:
            raise pipeline_error(PipelineErrorCode.STORYBOARD_INVALID)
        storyboard = approved.content
        style = await custom_style(deps, job, storyboard.style_skill)
        try:
            sections = await gather_sections(web_providers(deps, job), job)
        except IsolationViolationError:
            raise pipeline_error(PipelineErrorCode.CONTEXT_ISOLATION_VIOLATION) from None
        reference = collect_reference(sections)
        library = source_uses(list((await cited_passages(deps, job, storyboard)).items))
        web = reference.contribution("web")
        pages = web.sources if web is not None else ()
        if deps.recorder is not None:
            await deps.recorder.record(
                job_id,
                memories=(),
                sources=[*library, *pages],
                skills=[style.use()] if style is not None else [],
            )
        payload: dict[str, JsonValue] = {"skills": [storyboard.style_skill], **reference_payload(job, reference)}
        if library:
            payload["sourceIds"] = [str(source.source_id) for source in library]
        if style is not None:
            payload["pinnedSkills"] = [storyboard.style_skill]
            payload["userSkills"] = [storyboard.style_skill]
        await emit(deps, job_id, EventType.CONTEXT_READY, Stage.CONTEXT, payload)
        result: PipelineState = {"web_pages": card_pages(pages)}
        if style is not None:
            result.update(
                {
                    "style_tokens": style.tokens,
                    "user_skills": {storyboard.style_skill: str(style.skill.summary.version_id)},
                    "pinned_skills": [storyboard.style_skill],
                }
            )
        return result
