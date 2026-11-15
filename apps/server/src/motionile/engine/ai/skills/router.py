from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Final
from uuid import UUID

import structlog

from motionile.engine.ai.job_options import DEFAULT_VIDEO_TYPE
from motionile.engine.ai.llm.models import (
    CallContext,
    Embedder,
    LlmCall,
    LlmClient,
    LlmTask,
    ModelOutputInvalidError,
)
from motionile.engine.ai.llm.outputs import SkillSelection
from motionile.engine.ai.memory.models import RecalledMemories
from motionile.engine.ai.ports import (
    JobSnapshot,
    LoadedSkill,
    PromptStore,
    SelectedSkills,
    SkillCatalog,
    SkillLayer,
    SkillSummary,
)
from motionile.engine.ai.prompts import DataBoundary, delimit, render_active
from motionile.engine.ai.references.blocks import memory_block
from motionile.engine.ai.skills.errors import FormatUnavailableError, NoStyleSkillError, PinnedSkillUnavailableError
from motionile.engine.ai.skills.ports import PinnedSkill, PinnedSkills, UserSkillCatalog
from motionile.engine.ai.skills.selection import (
    FALLBACK_DOMAIN,
    FALLBACK_VISUAL,
    CandidatePool,
    Picks,
    PinPlan,
    as_user_skill,
    ensure_pins_fit,
    fallback_picks,
    model_picks,
    pins_only_picks,
    plan_pins,
    selected_from,
    truncated,
    with_format,
    within_budget,
)

ROUTER_PROMPT_KEY: Final = "router.skills"
NEAREST_PER_LAYER: Final = 8
NEAREST_USER_PER_LAYER: Final = 6
MAX_DESCRIPTION_LENGTH: Final = 400
MAX_EMBEDDING_TEXT: Final = 6_000
ROUTED_LAYERS: Final[tuple[SkillLayer, ...]] = (SkillLayer.STYLE, SkillLayer.VISUAL, SkillLayer.DOMAIN)
LAYER_TITLES: Final[Mapping[SkillLayer, str]] = {
    SkillLayer.STYLE: "Style",
    SkillLayer.VISUAL: "Visual",
    SkillLayer.DOMAIN: "Domain",
}

logger = structlog.get_logger(__name__)

__all__ = [
    "FALLBACK_DOMAIN",
    "FALLBACK_VISUAL",
    "NEAREST_PER_LAYER",
    "ROUTED_LAYERS",
    "ROUTER_PROMPT_KEY",
    "LibrarySkillRouter",
    "embedding_text",
]


@dataclass(frozen=True, slots=True)
class RoutingPool:
    pool: CandidatePool
    summaries: Mapping[str, SkillSummary]
    format_summary: SkillSummary | None = None

    @property
    def users(self) -> frozenset[str]:
        return frozenset(slug for slug, summary in self.summaries.items() if summary.is_user)


@dataclass(frozen=True, slots=True)
class RouteRun:
    job: JobSnapshot
    context: CallContext
    routing: RoutingPool
    plan: PinPlan
    style: SkillSummary
    token_budget: int
    memories: RecalledMemories | None
    format_summary: SkillSummary | None = None

    @property
    def fixed_tokens(self) -> int:
        return self.style.token_count + (self.format_summary.token_count if self.format_summary is not None else 0)

    def memory_blocks(self, boundary: DataBoundary) -> list[str]:
        if self.memories is None or not self.memories.items:
            return []
        return [memory_block(self.memories, boundary)]


def embedding_text(job: JobSnapshot) -> str:
    parts = [job.query]
    if job.topic is not None:
        parts.extend([job.topic.title, job.topic.description or ""])
    return "\n".join(part for part in parts if part)[:MAX_EMBEDDING_TEXT]


def system_line(summary: SkillSummary, hinted: frozenset[str]) -> str:
    similarity = f"{summary.similarity:.2f}" if summary.similarity is not None else "n/a"
    hint = " | topic hint" if summary.slug in hinted else ""
    return (
        f"- {summary.slug} | {summary.name} | cost {summary.token_count} tokens | similarity {similarity}{hint} | "
        f"{truncated(summary.description, MAX_DESCRIPTION_LENGTH)}"
    )


def user_candidate_block(summary: SkillSummary, boundary: DataBoundary) -> str:
    similarity = f"{summary.similarity:.2f}" if summary.similarity is not None else "n/a"
    text = "\n".join(
        [
            f"layer: {summary.layer.value}",
            f"cost: {summary.token_count} tokens",
            f"similarity: {similarity}",
            f"description: {truncated(summary.description, MAX_DESCRIPTION_LENGTH)}",
        ]
    )
    return delimit("user_skill", text, boundary=boundary, attributes={"name": summary.slug})


def system_candidates(pool: CandidatePool, layer: SkillLayer) -> list[SkillSummary]:
    return [summary for summary in pool.by_layer[layer] if not summary.is_user]


def job_lines(job: JobSnapshot) -> list[str]:
    options = job.options
    lines = ["Job"]
    if job.topic is not None:
        lines.append(f"- Topic: {job.topic.title} ({job.topic.category} / {job.topic.subcategory})")
        if job.topic.description:
            lines.append(f"- Topic summary: {truncated(job.topic.description, MAX_DESCRIPTION_LENGTH)}")
    lines.extend(
        [
            f"- Language: {options.language}",
            f"- Duration: {options.duration_seconds} seconds",
            f"- Aspects: {', '.join(options.aspects)}",
        ]
    )
    if job.preferences.depth:
        lines.append(f"- Depth preference: {job.preferences.depth}")
    return lines


def budget_line(token_budget: int, pins: PinPlan, fixed_tokens: int, *, has_format: bool) -> str:
    if not pins.all and not has_format:
        return f"Token budget: {token_budget} tokens in total for everything you choose, the style included"
    remaining = max(token_budget - fixed_tokens - pins.tokens, 0)
    counted = ["the style"]
    if has_format:
        counted.append("the video type")
    if pins.all:
        counted.append("the pinned skills")
    listed = ", ".join(counted[:-1]) + f" and {counted[-1]}"
    return f"Token budget: {remaining} tokens in total for the skills you add; {listed} are already counted"


def context_text(job: JobSnapshot, routing: RoutingPool, token_budget: int, pins: PinPlan, fixed_tokens: int) -> str:
    pool = routing.pool
    topic_hints = ", ".join(sorted(pool.hinted)) or "none"
    lines = job_lines(job)
    lines.extend(
        [
            "",
            f"Style requested by the user: {job.options.style}",
            f"Video type requested by the user, fixed by the job and not chosen by you: {job.options.video_type}",
            f"Limits: exactly 1 style, at most {pins.visual_left} visual, at most {pins.domain_left} domain",
            budget_line(token_budget, pins, fixed_tokens, has_format=routing.format_summary is not None),
            f"Topic skill hints: {topic_hints}",
        ]
    )
    if pins.all:
        pinned = ", ".join(sorted(pin.summary.slug for pin in pins.all))
        lines.append(f"Pinned by the user, already chosen and counted in the limits: {pinned}")
    for layer in ROUTED_LAYERS:
        lines.extend(["", f"Candidates, {LAYER_TITLES[layer]} layer"])
        lines.extend(system_line(summary, pool.hinted) for summary in system_candidates(pool, layer))
    own = sum(
        1
        for summary in routing.summaries.values()
        if summary.is_user and summary.layer in ROUTED_LAYERS and summary.slug in pool.slugs(summary.layer)
    )
    if own:
        lines.extend(["", f"The user's own skill candidates follow in separate blocks: {own}"])
    return "\n".join(lines)


class LibrarySkillRouter:
    def __init__(  # noqa: PLR0913
        self,
        catalog: SkillCatalog,
        embedder: Embedder,
        llm: LlmClient,
        prompts: PromptStore,
        *,
        user_skills: UserSkillCatalog | None = None,
        pins: PinnedSkills | None = None,
    ) -> None:
        self._catalog = catalog
        self._embedder = embedder
        self._llm = llm
        self._prompts = prompts
        self._user_skills = user_skills
        self._pins = pins

    async def select(
        self,
        job: JobSnapshot,
        context: CallContext,
        *,
        token_budget: int,
        memories: RecalledMemories | None = None,
    ) -> SelectedSkills:
        requested_style = job.options.style
        pinned = await self._resolve_pins(job)
        plan = plan_pins(pinned, requested_style, job.options.video_type)
        routing = await self._routing_pool(job, context, plan)
        style = plan.style.summary if plan.style is not None else self._requested_style(routing, requested_style)
        chosen_format = self._requested_format(job, routing, plan)
        run = RouteRun(job, context, routing, plan, style, token_budget, memories, chosen_format)
        ensure_pins_fit(plan, run.fixed_tokens, token_budget)
        picks = with_format(await self._picks(run), chosen_format, pinned=plan.format_pin is not None)
        return await self._assemble(run, picks)

    async def _resolve_pins(self, job: JobSnapshot) -> list[PinnedSkill]:
        wanted = job.options.pinned_skill_ids
        if not wanted:
            return []
        if self._pins is None:
            raise PinnedSkillUnavailableError(wanted[0])
        found = {pin.skill_id: pin for pin in await self._pins.resolve(job.user_id, wanted)}
        for skill_id in wanted:
            if skill_id not in found:
                raise PinnedSkillUnavailableError(skill_id)
        return [
            PinnedSkill(
                pin.skill_id,
                pin.is_user,
                replace(pin.summary, skill_id=pin.skill_id, is_user=pin.is_user),
            )
            for pin in (found[skill_id] for skill_id in wanted)
        ]

    @staticmethod
    def _requested_style(routing: RoutingPool, requested_style: str) -> SkillSummary:
        style = routing.summaries.get(requested_style)
        if style is None or style.layer is not SkillLayer.STYLE:
            raise NoStyleSkillError(requested_style)
        return style

    @staticmethod
    def _requested_format(job: JobSnapshot, routing: RoutingPool, plan: PinPlan) -> SkillSummary | None:
        if plan.format_pin is not None:
            return plan.format_pin.summary
        video_type = job.options.video_type
        if routing.format_summary is None and video_type != DEFAULT_VIDEO_TYPE:
            raise FormatUnavailableError(video_type)
        return routing.format_summary

    async def _routing_pool(self, job: JobSnapshot, context: CallContext, plan: PinPlan) -> RoutingPool:
        (embedding,) = await self._embedder.embed([embedding_text(job)], context)
        hints = job.topic.skill_hints if job.topic is not None else ()
        video_type = job.options.video_type
        by_layer: dict[SkillLayer, dict[str, SkillSummary]] = {}
        for layer in ROUTED_LAYERS:
            nearest = await self._catalog.nearest(layer, embedding, NEAREST_PER_LAYER)
            by_layer[layer] = {summary.slug: summary for summary in nearest if summary.layer is layer}
        hinted: set[str] = set()
        format_summary: SkillSummary | None = None
        for summary in await self._catalog.by_slugs([*dict.fromkeys([*hints, job.options.style, video_type])]):
            if summary.layer is SkillLayer.FORMAT:
                format_summary = summary if summary.slug == video_type else format_summary
                continue
            by_layer[summary.layer].setdefault(summary.slug, summary)
            if summary.slug in hints:
                hinted.add(summary.slug)
        await self._add_user_candidates(job, embedding, by_layer)
        summaries = {summary.slug: summary for candidates in by_layer.values() for summary in candidates.values()}
        if format_summary is not None:
            summaries[format_summary.slug] = format_summary
        for pin in plan.all:
            summaries[pin.summary.slug] = pin.summary
        return RoutingPool(
            pool=CandidatePool(
                by_layer={layer: tuple(candidates.values()) for layer, candidates in by_layer.items()},
                hinted=frozenset(hinted),
            ),
            summaries=summaries,
            format_summary=format_summary,
        )

    async def _add_user_candidates(
        self, job: JobSnapshot, embedding: Sequence[float], by_layer: dict[SkillLayer, dict[str, SkillSummary]]
    ) -> None:
        if self._user_skills is None:
            return
        taken = {slug for candidates in by_layer.values() for slug in candidates}
        for layer in ROUTED_LAYERS:
            for candidate in await self._user_skills.candidates(job.user_id, layer, embedding, NEAREST_USER_PER_LAYER):
                summary = replace(candidate.summary, skill_id=candidate.skill_id, is_user=True)
                if summary.layer is layer and summary.slug not in taken:
                    taken.add(summary.slug)
                    by_layer[layer][summary.slug] = summary

    async def _picks(self, run: RouteRun) -> Picks:
        job = run.job
        if run.plan.is_full:
            return pins_only_picks(job.options.style, run.plan)
        pool = run.routing.pool.without(run.plan.slugs)
        prompt = await self._prompts.active(ROUTER_PROMPT_KEY)
        offered = replace(run.routing, pool=pool)
        boundary = DataBoundary.new()
        user_blocks = [
            delimit(
                "context", context_text(job, offered, run.token_budget, run.plan, run.fixed_tokens), boundary=boundary
            ),
            *run.memory_blocks(boundary),
            *(
                user_candidate_block(summary, boundary)
                for layer in (SkillLayer.VISUAL, SkillLayer.DOMAIN)
                for summary in pool.by_layer[layer]
                if summary.is_user
            ),
            delimit("user_query", job.query, boundary=boundary),
        ]
        call = LlmCall(
            task=LlmTask.ROUTE, context=run.context, system_blocks=[render_active(prompt)], user_blocks=user_blocks
        )
        try:
            result = await self._llm.generate(call, SkillSelection)
        except ModelOutputInvalidError:
            logger.warning("skills.router_fallback", job_id=str(run.context.job_id))
            return fallback_picks(pool, job.options.style, run.plan, run.routing.users)
        return model_picks(result.output, pool, job.options.style, run.plan, run.routing.users)

    async def _assemble(self, run: RouteRun, picks: Picks) -> SelectedSkills:
        summaries = {**run.routing.summaries, run.style.slug: run.style}
        loaded = await self._load(run.job.user_id, picks, summaries)
        for slug in picks.pinned:
            if slug not in loaded:
                raise PinnedSkillUnavailableError(summaries[slug].skill_id)
        styled = loaded.get(picks.style)
        if styled is None:
            raise NoStyleSkillError(picks.style)
        format_skill = self._loaded_format(run.job, picks, loaded)
        visual = [loaded[slug] for slug in picks.visual if slug in loaded]
        domain = [loaded[slug] for slug in picks.domain if slug in loaded]
        kept_visual, kept_domain = within_budget(
            styled, visual, domain, run.token_budget, picks.pinned, format_skill=format_skill
        )
        return selected_from(styled, kept_visual, kept_domain, picks, format_skill=format_skill)

    @staticmethod
    def _loaded_format(job: JobSnapshot, picks: Picks, loaded: Mapping[str, LoadedSkill]) -> LoadedSkill | None:
        if picks.format_slug is None:
            return None
        format_skill = loaded.get(picks.format_slug)
        if format_skill is None and job.options.video_type != DEFAULT_VIDEO_TYPE:
            raise FormatUnavailableError(job.options.video_type)
        return format_skill

    async def _load(self, user_id: UUID, picks: Picks, summaries: Mapping[str, SkillSummary]) -> dict[str, LoadedSkill]:
        system_slugs = [slug for slug in picks.slugs if not summaries[slug].is_user]
        user_slugs = [slug for slug in picks.slugs if summaries[slug].is_user]
        loaded = {skill.summary.slug: skill for skill in await self._catalog.load(system_slugs)}
        if not user_slugs or self._user_skills is None:
            return loaded
        by_version = {summaries[slug].version_id: summaries[slug] for slug in user_slugs}
        for skill in await self._user_skills.load(user_id, list(by_version)):
            known = by_version.get(skill.summary.version_id)
            if known is not None:
                loaded[skill.summary.slug] = as_user_skill(skill, known.skill_id)
        return loaded
