from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Final
from uuid import UUID

import structlog

from motionile.engine.ai.llm.models import (
    CallContext,
    Embedder,
    LlmCall,
    LlmClient,
    LlmTask,
    ModelOutputInvalidError,
)
from motionile.engine.ai.llm.outputs import SkillSelection
from motionile.engine.ai.ports import (
    JobSnapshot,
    LoadedSkill,
    PromptStore,
    SelectedSkills,
    SkillCatalog,
    SkillLayer,
    SkillSummary,
)
from motionile.engine.ai.prompts import delimit, render_active
from motionile.engine.ai.skills.errors import NoStyleSkillError, PinnedSkillUnavailableError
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
    within_budget,
)

ROUTER_PROMPT_KEY: Final = "router.skills"
NEAREST_PER_LAYER: Final = 8
NEAREST_USER_PER_LAYER: Final = 6
MAX_DESCRIPTION_LENGTH: Final = 400
MAX_EMBEDDING_TEXT: Final = 6_000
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
    "ROUTER_PROMPT_KEY",
    "LibrarySkillRouter",
    "embedding_text",
]


@dataclass(frozen=True, slots=True)
class RoutingPool:
    pool: CandidatePool
    summaries: Mapping[str, SkillSummary]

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
    reference_blocks: Sequence[str]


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


def user_candidate_block(summary: SkillSummary) -> str:
    similarity = f"{summary.similarity:.2f}" if summary.similarity is not None else "n/a"
    text = "\n".join(
        [
            f"layer: {summary.layer.value}",
            f"cost: {summary.token_count} tokens",
            f"similarity: {similarity}",
            f"description: {truncated(summary.description, MAX_DESCRIPTION_LENGTH)}",
        ]
    )
    return delimit("user_skill", text, attributes={"name": summary.slug})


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


def budget_line(token_budget: int, pins: PinPlan, style_tokens: int) -> str:
    if not pins.all:
        return f"Token budget: {token_budget} tokens in total for everything you choose, the style included"
    remaining = max(token_budget - style_tokens - pins.tokens, 0)
    return (
        f"Token budget: {remaining} tokens in total for the skills you add; "
        "the style and the pinned skills are already counted"
    )


def context_text(job: JobSnapshot, routing: RoutingPool, token_budget: int, pins: PinPlan, style_tokens: int) -> str:
    pool = routing.pool
    topic_hints = ", ".join(sorted(pool.hinted)) or "none"
    lines = job_lines(job)
    lines.extend(
        [
            "",
            f"Style requested by the user: {job.options.style}",
            f"Limits: exactly 1 style, at most {pins.visual_left} visual, at most {pins.domain_left} domain",
            budget_line(token_budget, pins, style_tokens),
            f"Topic skill hints: {topic_hints}",
        ]
    )
    if pins.all:
        pinned = ", ".join(sorted(pin.summary.slug for pin in pins.all))
        lines.append(f"Pinned by the user, already chosen and counted in the limits: {pinned}")
    for layer in SkillLayer:
        lines.extend(["", f"Candidates, {LAYER_TITLES[layer]} layer"])
        lines.extend(system_line(summary, pool.hinted) for summary in system_candidates(pool, layer))
    own = sum(
        1 for summary in routing.summaries.values() if summary.is_user and summary.slug in pool.slugs(summary.layer)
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
        reference_blocks: Sequence[str] = (),
    ) -> SelectedSkills:
        requested_style = job.options.style
        pinned = await self._resolve_pins(job)
        plan = plan_pins(pinned, requested_style)
        routing = await self._routing_pool(job, context, plan)
        style = plan.style.summary if plan.style is not None else self._requested_style(routing, requested_style)
        ensure_pins_fit(plan, style.token_count, token_budget)
        run = RouteRun(job, context, routing, plan, style, token_budget, reference_blocks)
        return await self._assemble(run, await self._picks(run))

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

    async def _routing_pool(self, job: JobSnapshot, context: CallContext, plan: PinPlan) -> RoutingPool:
        (embedding,) = await self._embedder.embed([embedding_text(job)], context)
        hints = job.topic.skill_hints if job.topic is not None else ()
        by_layer: dict[SkillLayer, dict[str, SkillSummary]] = {}
        for layer in SkillLayer:
            nearest = await self._catalog.nearest(layer, embedding, NEAREST_PER_LAYER)
            by_layer[layer] = {summary.slug: summary for summary in nearest if summary.layer is layer}
        hinted: set[str] = set()
        for summary in await self._catalog.by_slugs([*dict.fromkeys([*hints, job.options.style])]):
            by_layer[summary.layer].setdefault(summary.slug, summary)
            if summary.slug in hints:
                hinted.add(summary.slug)
        await self._add_user_candidates(job, embedding, by_layer)
        summaries = {summary.slug: summary for candidates in by_layer.values() for summary in candidates.values()}
        for pin in plan.all:
            summaries[pin.summary.slug] = pin.summary
        return RoutingPool(
            pool=CandidatePool(
                by_layer={layer: tuple(candidates.values()) for layer, candidates in by_layer.items()},
                hinted=frozenset(hinted),
            ),
            summaries=summaries,
        )

    async def _add_user_candidates(
        self, job: JobSnapshot, embedding: Sequence[float], by_layer: dict[SkillLayer, dict[str, SkillSummary]]
    ) -> None:
        if self._user_skills is None:
            return
        taken = {slug for candidates in by_layer.values() for slug in candidates}
        for layer in SkillLayer:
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
        offered = RoutingPool(pool, run.routing.summaries)
        user_blocks = [
            delimit("context", context_text(job, offered, run.token_budget, run.plan, run.style.token_count)),
            *run.reference_blocks,
            *(
                user_candidate_block(summary)
                for layer in (SkillLayer.VISUAL, SkillLayer.DOMAIN)
                for summary in pool.by_layer[layer]
                if summary.is_user
            ),
            delimit("user_query", job.query),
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
        visual = [loaded[slug] for slug in picks.visual if slug in loaded]
        domain = [loaded[slug] for slug in picks.domain if slug in loaded]
        kept_visual, kept_domain = within_budget(styled, visual, domain, run.token_budget, picks.pinned)
        return selected_from(styled, kept_visual, kept_domain, picks)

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
