from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Final
from uuid import UUID

from motionile.engine.ai.llm.outputs import SkillChoice, SkillSelection
from motionile.engine.ai.ports import LoadedSkill, SelectedSkills, SkillLayer, SkillSummary
from motionile.engine.ai.skills.errors import PinnedSkillsUnfitError
from motionile.engine.ai.skills.ports import PinnedSkill

MAX_VISUAL: Final = 3
MAX_DOMAIN: Final = 2
FALLBACK_VISUAL: Final = 2
FALLBACK_DOMAIN: Final = 1
MAX_REASON_LENGTH: Final = 160
MAX_FORMAT: Final = 1
LAYER_LIMITS: Final[Mapping[SkillLayer, int]] = MappingProxyType(
    {SkillLayer.STYLE: 1, SkillLayer.VISUAL: MAX_VISUAL, SkillLayer.DOMAIN: MAX_DOMAIN, SkillLayer.FORMAT: MAX_FORMAT}
)
REQUESTED_STYLE_REASON: Final = "The style requested for this video."
REQUESTED_FORMAT_REASON: Final = "The video type requested for this video."
PINNED_REASON: Final = "Pinned for this video."
SIMILARITY_REASON: Final = "Closest match to the request by similarity."
HINT_REASON: Final = "Suggested by the topic catalog."
NO_REASON: Final = "Chosen for this video."
PIN_STYLE_CONFLICT: Final = "pin_style_conflict"
PIN_BUDGET_EXCEEDED: Final = "pin_token_budget"
PIN_DUPLICATE: Final = "pin_duplicate"
PIN_FORMAT_CONFLICT: Final = "pin_format_conflict"
LIMIT_REASONS: Final[Mapping[SkillLayer, str]] = MappingProxyType(
    {
        SkillLayer.STYLE: "pin_style_limit",
        SkillLayer.VISUAL: "pin_visual_limit",
        SkillLayer.DOMAIN: "pin_domain_limit",
        SkillLayer.FORMAT: "pin_format_limit",
    }
)


def truncated(text: str, limit: int) -> str:
    collapsed = " ".join(text.split())
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[: limit - 1].rstrip() + "\N{HORIZONTAL ELLIPSIS}"


@dataclass(frozen=True, slots=True)
class CandidatePool:
    by_layer: Mapping[SkillLayer, tuple[SkillSummary, ...]]
    hinted: frozenset[str]

    def slugs(self, layer: SkillLayer) -> frozenset[str]:
        return frozenset(summary.slug for summary in self.by_layer[layer])

    def ranked(self, layer: SkillLayer) -> tuple[SkillSummary, ...]:
        return tuple(sorted(self.by_layer[layer], key=self._rank))

    def without(self, slugs: frozenset[str]) -> "CandidatePool":
        return CandidatePool(
            by_layer={
                layer: tuple(summary for summary in candidates if summary.slug not in slugs)
                for layer, candidates in self.by_layer.items()
            },
            hinted=self.hinted,
        )

    def _rank(self, summary: SkillSummary) -> tuple[int, int, float, str]:
        similarity = summary.similarity if summary.similarity is not None else -1.0
        return (0 if summary.is_user else 1, 0 if summary.slug in self.hinted else 1, -similarity, summary.slug)


@dataclass(frozen=True, slots=True)
class Picks:
    style: str
    visual: tuple[str, ...]
    domain: tuple[str, ...]
    reasons: Mapping[str, str]
    pinned: frozenset[str] = frozenset()
    format_slug: str | None = None

    @property
    def slugs(self) -> tuple[str, ...]:
        formats = () if self.format_slug is None else (self.format_slug,)
        return (self.style, *formats, *self.visual, *self.domain)


@dataclass(frozen=True, slots=True)
class PinPlan:
    style: PinnedSkill | None
    visual: tuple[PinnedSkill, ...]
    domain: tuple[PinnedSkill, ...]
    format_pin: PinnedSkill | None = None

    @property
    def all(self) -> tuple[PinnedSkill, ...]:
        return tuple(pin for pin in (self.style, self.format_pin, *self.visual, *self.domain) if pin is not None)

    @property
    def slugs(self) -> frozenset[str]:
        return frozenset(pin.summary.slug for pin in self.all)

    @property
    def tokens(self) -> int:
        return sum(pin.summary.token_count for pin in (*self.visual, *self.domain))

    @property
    def visual_left(self) -> int:
        return MAX_VISUAL - len(self.visual)

    @property
    def domain_left(self) -> int:
        return MAX_DOMAIN - len(self.domain)

    @property
    def is_full(self) -> bool:
        return self.visual_left <= 0 and self.domain_left <= 0


def plan_pins(pins: Sequence[PinnedSkill], requested_style: str, video_type: str | None = None) -> PinPlan:
    skill_ids = [pin.skill_id for pin in pins]
    if len(set(skill_ids)) != len(skill_ids):
        raise PinnedSkillsUnfitError(PIN_DUPLICATE)
    by_layer = {layer: tuple(pin for pin in pins if pin.summary.layer is layer) for layer in SkillLayer}
    for layer, limit in LAYER_LIMITS.items():
        if len(by_layer[layer]) > limit:
            raise PinnedSkillsUnfitError(LIMIT_REASONS[layer])
    style = by_layer[SkillLayer.STYLE][0] if by_layer[SkillLayer.STYLE] else None
    if style is not None and style.summary.slug != requested_style:
        raise PinnedSkillsUnfitError(PIN_STYLE_CONFLICT)
    format_pin = by_layer[SkillLayer.FORMAT][0] if by_layer[SkillLayer.FORMAT] else None
    if format_pin is not None and not format_pin.is_user and format_pin.summary.slug != video_type:
        raise PinnedSkillsUnfitError(PIN_FORMAT_CONFLICT)
    return PinPlan(
        style=style,
        visual=by_layer[SkillLayer.VISUAL],
        domain=by_layer[SkillLayer.DOMAIN],
        format_pin=format_pin,
    )


def ensure_pins_fit(plan: PinPlan, fixed_tokens: int, token_budget: int) -> None:
    if plan.all and fixed_tokens + plan.tokens > token_budget:
        raise PinnedSkillsUnfitError(PIN_BUDGET_EXCEEDED)


def with_format(picks: Picks, summary: SkillSummary | None, *, pinned: bool) -> Picks:
    if summary is None:
        return picks
    reason = PINNED_REASON if pinned else REQUESTED_FORMAT_REASON
    return replace(picks, format_slug=summary.slug, reasons={**picks.reasons, summary.slug: reason})


def clean_reason(choice: SkillChoice) -> str:
    return truncated(choice.reason, MAX_REASON_LENGTH)


def kept_choices(choices: Sequence[SkillChoice], allowed: frozenset[str], limit: int) -> list[SkillChoice]:
    seen: set[str] = set()
    kept: list[SkillChoice] = []
    for choice in choices:
        if choice.slug in allowed and choice.slug not in seen:
            seen.add(choice.slug)
            kept.append(choice)
    return kept[: max(limit, 0)]


def user_first(slugs: Sequence[str], users: frozenset[str]) -> tuple[str, ...]:
    return (*(slug for slug in slugs if slug in users), *(slug for slug in slugs if slug not in users))


@dataclass(frozen=True, slots=True)
class Chosen:
    visual: Sequence[str]
    domain: Sequence[str]
    reasons: Mapping[str, str]
    users: frozenset[str] = frozenset()


def merged_picks(style: str, pins: PinPlan, chosen: Chosen) -> Picks:
    pinned_reasons = {pin.summary.slug: PINNED_REASON for pin in pins.all}
    return Picks(
        style=style,
        visual=(*(pin.summary.slug for pin in pins.visual), *user_first(chosen.visual, chosen.users)),
        domain=(*(pin.summary.slug for pin in pins.domain), *user_first(chosen.domain, chosen.users)),
        reasons={**chosen.reasons, **pinned_reasons},
        pinned=pins.slugs,
    )


def model_picks(
    selection: SkillSelection, pool: CandidatePool, requested_style: str, pins: PinPlan, users: frozenset[str]
) -> Picks:
    visual = kept_choices(selection.visual, pool.slugs(SkillLayer.VISUAL), pins.visual_left)
    domain = kept_choices(selection.domain, pool.slugs(SkillLayer.DOMAIN), pins.domain_left)
    reasons = {choice.slug: clean_reason(choice) for choice in (*visual, *domain)}
    style_reason = clean_reason(selection.style) if selection.style.slug == requested_style else None
    reasons[requested_style] = style_reason or REQUESTED_STYLE_REASON
    chosen = Chosen([choice.slug for choice in visual], [choice.slug for choice in domain], reasons, users)
    return merged_picks(requested_style, pins, chosen)


def reason_for_fallback(summary: SkillSummary, pool: CandidatePool) -> str:
    return HINT_REASON if summary.slug in pool.hinted else SIMILARITY_REASON


def fallback_picks(pool: CandidatePool, requested_style: str, pins: PinPlan, users: frozenset[str]) -> Picks:
    visual = pool.ranked(SkillLayer.VISUAL)[: max(min(FALLBACK_VISUAL, pins.visual_left), 0)]
    domain = pool.ranked(SkillLayer.DOMAIN)[: max(min(FALLBACK_DOMAIN, pins.domain_left), 0)]
    reasons = {summary.slug: reason_for_fallback(summary, pool) for summary in (*visual, *domain)}
    reasons[requested_style] = REQUESTED_STYLE_REASON
    chosen = Chosen([summary.slug for summary in visual], [summary.slug for summary in domain], reasons, users)
    return merged_picks(requested_style, pins, chosen)


def pins_only_picks(requested_style: str, pins: PinPlan) -> Picks:
    return merged_picks(requested_style, pins, Chosen([], [], {requested_style: REQUESTED_STYLE_REASON}))


def removal_order(
    visual: Sequence[LoadedSkill], domain: Sequence[LoadedSkill], pinned: frozenset[str]
) -> list[LoadedSkill]:
    routed_domain = [skill for skill in domain if skill.summary.slug not in pinned]
    routed_visual = [skill for skill in visual if skill.summary.slug not in pinned]
    ordered: list[LoadedSkill] = []
    for user in (False, True):
        ordered.extend(reversed([skill for skill in routed_domain if skill.summary.is_user is user]))
        ordered.extend(reversed([skill for skill in routed_visual if skill.summary.is_user is user]))
    return ordered


def within_budget(  # noqa: PLR0913
    style: LoadedSkill,
    visual: Sequence[LoadedSkill],
    domain: Sequence[LoadedSkill],
    token_budget: int,
    pinned: frozenset[str] = frozenset(),
    *,
    format_skill: LoadedSkill | None = None,
) -> tuple[list[LoadedSkill], list[LoadedSkill]]:
    kept_visual = list(visual)
    kept_domain = list(domain)
    candidates = removal_order(visual, domain, pinned)
    fixed = style.token_count + (format_skill.token_count if format_skill is not None else 0)

    def total() -> int:
        return fixed + sum(skill.token_count for skill in (*kept_visual, *kept_domain))

    while total() > token_budget and candidates:
        dropped = candidates.pop(0)
        if dropped in kept_domain:
            kept_domain.remove(dropped)
        else:
            kept_visual.remove(dropped)
    return kept_visual, kept_domain


def as_user_skill(skill: LoadedSkill, skill_id: UUID | None) -> LoadedSkill:
    return replace(skill, summary=replace(skill.summary, is_user=True, skill_id=skill_id))


def selected_from(
    style: LoadedSkill,
    visual: Sequence[LoadedSkill],
    domain: Sequence[LoadedSkill],
    picks: Picks,
    format_skill: LoadedSkill | None = None,
) -> SelectedSkills:
    formats = () if format_skill is None else (format_skill,)
    chosen = (style, *formats, *visual, *domain)
    reasons = {skill.summary.slug: picks.reasons.get(skill.summary.slug, NO_REASON) for skill in chosen}
    return SelectedSkills(
        style=style,
        visual=tuple(visual),
        domain=tuple(domain),
        reasons=MappingProxyType(reasons),
        pinned=picks.pinned & frozenset(skill.summary.slug for skill in chosen),
        format_skill=format_skill,
    )
