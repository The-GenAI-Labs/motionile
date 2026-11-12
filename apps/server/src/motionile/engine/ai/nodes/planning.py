from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Final
from uuid import UUID

from motionile.engine.ai.citations import sources_card_applies
from motionile.engine.ai.claims import ClaimInputs, QuoteInput
from motionile.engine.ai.formats.fields import fields_text, quotes_of
from motionile.engine.ai.formats.spec import FormatSpec
from motionile.engine.ai.graphs.deps import PipelineDependencies
from motionile.engine.ai.graphs.stages import Stage
from motionile.engine.ai.graphs.state import PipelineState
from motionile.engine.ai.llm.models import LlmCall, LlmTask
from motionile.engine.ai.memory.models import RecalledMemories
from motionile.engine.ai.nodes.blocks import (
    FormatPlan,
    PlanFlags,
    brand_block,
    format_fields_block,
    instructions_block,
    plan_context,
    query_block,
    storyboard_block,
)
from motionile.engine.ai.nodes.calls import PLANNER_KEY, load_selected, plan_metadata, system_blocks, user_skill_blocks
from motionile.engine.ai.nodes.common import call_context
from motionile.engine.ai.ports import JobBrand, JobSnapshot, SelectedSkills
from motionile.engine.ai.prompts.delimit import DataBoundary, delimit
from motionile.engine.ai.references.blocks import document_blocks, memory_block
from motionile.engine.ai.references.ports import RetrievedPassage
from motionile.engine.ai.skills.loader import shipped_format_specs
from motionile.engine.ai.storyboard import (
    MediaLimits,
    Storyboard,
    StoryboardExpectation,
    StoryboardIssue,
    StoryboardIssueCode,
    StoryboardLimits,
    StoryboardScene,
)
from motionile.engine.ai.storyboard_v3 import StoryboardV3
from motionile.engine.ai.storyboards import AnyStoryboard, validate_any_storyboard
from motionile.engine.brand.banned_words import find_banned

MAX_PLAN_ASKS = 2
WEB_KIND: Final = "web"
NO_MEDIA: Final = "none"
MAX_BANNED_TERMS_IN_MESSAGE: Final = 5


def brand_of(state: PipelineState) -> JobBrand | None:
    stored = state.get("brand")
    return JobBrand.model_validate(stored) if stored else None


def scene_copy(scene: StoryboardScene) -> str:
    return "\n".join([scene.narration, *scene.on_screen_text])


def banned_issues(storyboard: AnyStoryboard, words: Sequence[str]) -> list[StoryboardIssue]:
    if not words:
        return []
    issues: list[StoryboardIssue] = []
    header = find_banned(f"{storyboard.title}\n{storyboard.summary}", words)
    if header:
        issues.append(banned_issue(None, [match.word for match in header]))
    for scene in storyboard.planned_scenes:
        found = find_banned(scene_copy(scene), words)
        if found:
            issues.append(banned_issue(scene.id, [match.word for match in found]))
    return issues


def banned_issue(scene_id: str | None, words: Sequence[str]) -> StoryboardIssue:
    unique = sorted(set(words))
    where = f"Scene {scene_id}" if scene_id is not None else "The title or summary"
    shown = ", ".join(unique[:MAX_BANNED_TERMS_IN_MESSAGE])
    return StoryboardIssue(
        code=StoryboardIssueCode.BANNED_WORD,
        scene_id=scene_id,
        message=f"{where} uses words the brand never uses: {shown}. Rewrite it without them.",
        detail={"count": len(unique)},
    )


@dataclass(frozen=True, slots=True)
class PlanContext:
    deps: PipelineDependencies
    job: JobSnapshot
    state: PipelineState
    skills: SelectedSkills
    memories: RecalledMemories | None = None
    passages: tuple[RetrievedPassage, ...] = ()
    brand: JobBrand | None = None

    @classmethod
    async def load(cls, deps: PipelineDependencies, state: PipelineState, job: JobSnapshot) -> "PlanContext":
        skills = await load_selected(deps, state, job.user_id)
        memories = await memories_of(deps, state, job)
        passages = await passages_of(deps, state, job)
        return cls(deps, job, state, skills, memories, passages, brand_of(state))

    @property
    def chunk_ids(self) -> frozenset[UUID]:
        return frozenset(UUID(chunk_id) for chunk_id in self.state.get("chunk_ids", []))

    @property
    def grounded(self) -> bool:
        return bool(self.chunk_ids)

    @property
    def format_spec(self) -> FormatSpec | None:
        if self.skills.format_skill is None:
            return None
        return shipped_format_specs().get(self.job.options.video_type)

    @property
    def uses_v3(self) -> bool:
        return self.format_spec is not None

    @property
    def media_cap(self) -> int:
        media = self.deps.config.media
        if not media.enabled or self.job.options.media == NO_MEDIA:
            return 0
        return MediaLimits(media.max_requests_per_job).cap_for(self.format_spec)

    @property
    def card_expected(self) -> bool:
        return (
            self.grounded
            and self.job.options.show_sources_card
            and sources_card_applies(self.job.options.target_duration_ms, self.deps.config.max_duration_ms)
        )

    @property
    def limits(self) -> StoryboardLimits:
        base = self.deps.config.limits
        return replace(base, max_scenes=base.max_scenes - 1) if self.card_expected else base

    @property
    def claim_inputs(self) -> ClaimInputs:
        options = self.job.options
        parts = [self.job.query or (self.job.topic.title if self.job.topic is not None else "")]
        if options.format_fields is not None:
            parts.append(fields_text(options.format_fields))
        if self.instructions:
            parts.append(self.instructions)
        chunks = {str(passage.chunk_id): passage.text for passage in self.passages if passage.source_kind != WEB_KIND}
        web: dict[str, str] = {}
        for passage in self.passages:
            if passage.source_kind == WEB_KIND:
                web[str(passage.chunk_id)] = passage.text
                if passage.source_uri:
                    web[passage.source_uri] = passage.text
        quotes = tuple(QuoteInput(quote.text, quote.speaker) for quote in quotes_of(options.format_fields))
        return ClaimInputs(user_text="\n".join(parts), chunks=chunks, web=web, quotes=quotes)

    @property
    def expectation(self) -> StoryboardExpectation:
        options = self.job.options
        spec = self.format_spec
        if spec is None:
            return StoryboardExpectation(
                duration_ms=options.target_duration_ms,
                aspects=options.aspects,
                language=options.language,
                style=options.style,
            )
        return StoryboardExpectation(
            duration_ms=options.target_duration_ms,
            aspects=options.aspects,
            language=options.language,
            style=options.style,
            video_type=spec.slug,
            format_spec=spec,
            format_fields=options.format_fields,
            claim_inputs=self.claim_inputs,
            media_limits=MediaLimits(self.media_cap),
        )

    @property
    def scenes_to_change(self) -> list[str]:
        revision = self.job.options.revision
        return list(revision.scene_ids) if revision is not None else []

    @property
    def instructions(self) -> str | None:
        regenerated = self.state.get("instructions")
        if regenerated:
            return regenerated
        revision = self.job.options.revision
        return revision.instructions if revision is not None else None

    @property
    def format_plan(self) -> FormatPlan | None:
        spec = self.format_spec
        if spec is None:
            return None
        brand_id = str(self.brand.profile_id) if self.brand is not None else None
        return FormatPlan(spec, self.job.options.media, self.media_cap, brand_id)

    def check(self, storyboard: AnyStoryboard) -> list[StoryboardIssue]:
        issues = validate_any_storyboard(storyboard, self.expectation, self.limits)
        if self.brand is not None:
            issues.extend(banned_issues(storyboard, self.brand.copy_rules.banned_words))
        return issues

    def context_block(self, boundary: DataBoundary) -> str:
        return plan_context(
            self.job,
            [skill.summary.slug for skill in self.skills.visual],
            self.state.get("context_text", ""),
            self.limits,
            self.scenes_to_change,
            PlanFlags(grounded=self.grounded, closing_card=self.card_expected, format=self.format_plan),
            boundary=boundary,
        )

    def reference_blocks(self, boundary: DataBoundary) -> list[str]:
        blocks: list[str] = []
        if self.memories is not None and self.memories.items:
            blocks.append(memory_block(self.memories, boundary))
        blocks.extend(document_blocks(self.passages, boundary))
        return blocks

    def format_blocks(self, boundary: DataBoundary) -> list[str]:
        blocks: list[str] = []
        fields = self.job.options.format_fields
        if self.uses_v3 and fields is not None:
            blocks.append(format_fields_block(fields, boundary))
        if self.brand is not None:
            blocks.append(brand_block(self.brand, boundary))
        return blocks

    def leading_blocks(self, boundary: DataBoundary) -> list[str]:
        return [
            *user_skill_blocks(self.skills.all, boundary),
            self.context_block(boundary),
            *self.format_blocks(boundary),
            *self.reference_blocks(boundary),
        ]

    async def request(self, *, key: str, previous: AnyStoryboard | None, issues_text: str | None) -> AnyStoryboard:
        boundary = DataBoundary.new()
        blocks = [*self.leading_blocks(boundary), query_block(self.job, boundary)]
        if self.instructions:
            blocks.append(instructions_block(self.instructions, boundary))
        if previous is not None:
            blocks.append(storyboard_block(previous, boundary))
        if issues_text is not None:
            blocks.append(delimit("issues", issues_text, boundary=boundary))
        call = LlmCall(
            task=LlmTask.PLAN,
            context=call_context(self.job, Stage.PLAN, key),
            system_blocks=await system_blocks(self.deps, PLANNER_KEY, self.skills.all),
            user_blocks=blocks,
            metadata=plan_metadata(self.job),
        )
        output: type[Storyboard] | type[StoryboardV3] = StoryboardV3 if self.uses_v3 else Storyboard
        return (await self.deps.llm.generate(call, output)).output


async def memories_of(deps: PipelineDependencies, state: PipelineState, job: JobSnapshot) -> RecalledMemories | None:
    memory_ids = [UUID(memory_id) for memory_id in state.get("memory_ids", [])]
    if not memory_ids or deps.memory is None:
        return None
    recalled = await deps.memory.by_ids(job, memory_ids)
    return recalled if recalled.items else None


async def passages_of(
    deps: PipelineDependencies, state: PipelineState, job: JobSnapshot
) -> tuple[RetrievedPassage, ...]:
    chunk_ids = [UUID(chunk_id) for chunk_id in state.get("chunk_ids", [])]
    if not chunk_ids or deps.retriever is None:
        return ()
    passages = await deps.retriever.passages_by_ids(job, chunk_ids)
    order = {chunk_id: position for position, chunk_id in enumerate(chunk_ids)}
    return tuple(sorted(passages.items, key=lambda passage: order.get(passage.chunk_id, len(order))))
