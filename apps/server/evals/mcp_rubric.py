import re
from collections.abc import Iterable, Mapping
from typing import Final

from evals.mcp_catalogue import IDEMPOTENCY_FIELD, SPENDING_FIELDS, Catalogue, ToolCard
from motionile.mcp.registry import SUBMIT_POLICY

CASE_PREFIX: Final = "tool-"
EXAMPLE_MARK: Final = "Example:"
NO_ARGUMENTS: Final = "with no arguments"
MIN_DESCRIPTION_CHARS: Final = 100
MAX_DESCRIPTION_CHARS: Final = 1200
MAX_TOOL_NAME_CHARS: Final = 64
TOOL_NAME: Final = re.compile(rf"^[A-Za-z0-9_.-]{{1,{MAX_TOOL_NAME_CHARS}}}$")
READ_VERBS: Final = frozenset({"list", "get", "search", "validate", "estimate"})
DESTRUCTIVE_VERBS: Final = frozenset({"cancel", "delete", "revoke", "edit"})
TOOL_VERBS: Final = (
    "list",
    "get",
    "search",
    "create",
    "update",
    "regenerate",
    "approve",
    "revise",
    "validate",
    "render",
    "cancel",
    "delete",
    "revoke",
    "add",
    "draft",
)
TOOL_REFERENCE: Final = re.compile(rf"\b(?:{'|'.join(TOOL_VERBS)})(?:_[a-z]+)+\b")
USAGE_CUE: Final = re.compile(
    r"\b(?:use it|only (?:call|use) it|poll it|prefer|not needed|do not use|only share"
    r"|(?:use|call) [a-z_]+ (?:only )?(?:after|when|before|for|instead))\b",
    re.IGNORECASE,
)
SPENDING_CUE: Final = re.compile(r"\bspends? credits\b", re.IGNORECASE)
FREE_CUE: Final = re.compile(r"\bfree\b|\bno extra credits\b", re.IGNORECASE)
CONSENT_CUE: Final = re.compile(
    r"\btell the user\b|\buser\b[^.]{0,80}?\b(?:asks?|asked|wants?|agrees?|approved?|confirms?|reviews?)\b",
    re.IGNORECASE,
)
CONFIRM_CUE: Final = re.compile(r"\bconfirm", re.IGNORECASE)

LENGTH_OK: Final = "description_length_ok"
EXAMPLE_PRESENT: Final = "example_present"
EXAMPLE_VALID: Final = "example_arguments_valid"
USAGE_PRESENT: Final = "usage_guidance_present"
COST_DISCLOSED: Final = "cost_disclosed"
CONSENT_PRESENT: Final = "consent_cue_present"
ANNOTATIONS_EXPLICIT: Final = "annotations_explicit"
ANNOTATIONS_CONSISTENT: Final = "annotations_consistent"
REFERENCES_RESOLVE: Final = "tool_references_resolve"
CROSS_TOOL_FREE: Final = "cross_tool_reference_free"
RUBRIC_METRIC: Final = "description_rubric_pass"
INFORMATIONAL_CHECKS: Final = frozenset({CROSS_TOOL_FREE})


def description_case_id(name: str) -> str:
    return CASE_PREFIX + name.replace("_", "-")


def tool_of_case(case_id: str) -> str | None:
    if not case_id.startswith(CASE_PREFIX):
        return None
    return case_id.removeprefix(CASE_PREFIX).replace("-", "_")


def verb_of(name: str) -> str:
    return name.split("_", maxsplit=1)[0]


def example_text(description: str) -> str | None:
    index = description.rfind(EXAMPLE_MARK)
    if index < 0:
        return None
    text = description[index + len(EXAMPLE_MARK) :].strip()
    return text or None


def closing_quote(text: str, start: int) -> int:
    index = start + 1
    while index < len(text):
        if text[index] == "\\":
            index += 2
            continue
        if text[index] == '"':
            return index
        index += 1
    return -1


def top_level_keys(text: str) -> list[str] | None:
    if not text.startswith("{"):
        return None
    keys: list[str] = []
    depth = 0
    index = 0
    while index < len(text):
        character = text[index]
        if character == '"':
            end = closing_quote(text, index)
            if end < 0:
                return None
            if depth == 1 and text[end + 1 :].lstrip().startswith(":"):
                keys.append(text[index + 1 : end])
            index = end + 1
            continue
        if character in "{[":
            depth += 1
        elif character in "}]":
            depth -= 1
            if depth == 0:
                return keys
        index += 1
    return None


def example_arguments_valid(card: ToolCard) -> bool:
    text = example_text(card.description)
    if text is None:
        return False
    if text.startswith(card.name) and NO_ARGUMENTS in text:
        return not card.required
    keys = top_level_keys(text)
    if keys is None or len(set(keys)) != len(keys):
        return False
    return set(keys) <= set(card.properties) and set(card.required) <= set(keys)


def cost_disclosed(card: ToolCard) -> bool:
    text = card.description
    if card.spending:
        return (
            SPENDING_CUE.search(text) is not None
            and FREE_CUE.search(text) is None
            and all(field in text for field in SPENDING_FIELDS)
        )
    return FREE_CUE.search(text) is not None and SPENDING_CUE.search(text) is None


def annotation_problems(card: ToolCard) -> list[str]:
    problems: list[str] = []
    verb = verb_of(card.name)
    if card.read_only != (verb in READ_VERBS):
        problems.append("readOnlyHint disagrees with the tool's verb")
    if card.destructive != (verb in DESTRUCTIVE_VERBS):
        problems.append("destructiveHint disagrees with the tool's verb")
    if card.read_only and not card.idempotent:
        problems.append("a read-only tool must be idempotent")
    if card.read_only and card.confirmable:
        problems.append("a read-only tool needs no confirmation")
    if card.spending:
        if not set(SPENDING_FIELDS) <= set(card.required):
            problems.append("a spending tool must require maxCredits and idempotencyKey")
        if not card.idempotent:
            problems.append("a spending tool with an idempotencyKey must be idempotent")
    elif IDEMPOTENCY_FIELD in card.properties and not card.idempotent:
        problems.append("a tool with an idempotencyKey must be idempotent")
    if (SUBMIT_POLICY in card.rate_policies) != card.spending:
        problems.append("only spending tools take the submit rate limit")
    if card.confirmable and (not card.guarded or CONFIRM_CUE.search(card.description) is None):
        problems.append("a tool that asks for confirmation must say so and be guarded")
    return problems


def annotations_explicit(card: ToolCard) -> bool:
    return (
        card.hints.explicit
        and bool(card.title)
        and card.hints.title == card.title
        and TOOL_NAME.fullmatch(card.name) is not None
    )


def referenced_tools(text: str) -> set[str]:
    return {match.group(0) for match in TOOL_REFERENCE.finditer(text)}


def references_resolve(text: str, catalogue: Catalogue) -> bool:
    return referenced_tools(text) <= catalogue.names


def rubric_checks(card: ToolCard, catalogue: Catalogue) -> dict[str, bool]:
    checks = {
        LENGTH_OK: MIN_DESCRIPTION_CHARS <= len(card.description) <= MAX_DESCRIPTION_CHARS,
        EXAMPLE_PRESENT: example_text(card.description) is not None,
        EXAMPLE_VALID: example_arguments_valid(card),
        USAGE_PRESENT: USAGE_CUE.search(card.description) is not None,
        COST_DISCLOSED: cost_disclosed(card),
        ANNOTATIONS_EXPLICIT: annotations_explicit(card),
        ANNOTATIONS_CONSISTENT: not annotation_problems(card),
        REFERENCES_RESOLVE: references_resolve(card.description, catalogue),
        CROSS_TOOL_FREE: not (referenced_tools(card.description) - {card.name}),
    }
    if card.guarded:
        checks[CONSENT_PRESENT] = CONSENT_CUE.search(card.description) is not None
    return checks


def rubric_passed(checks: Mapping[str, bool]) -> bool:
    return all(value for name, value in checks.items() if name not in INFORMATIONAL_CHECKS)


def prompt_references_resolve(catalogue: Catalogue) -> bool:
    texts: Iterable[str] = (f"{prompt.description}\n{prompt.template}" for prompt in catalogue.prompts)
    return all(references_resolve(text, catalogue) for text in texts)


def catalogue_matches_scopes(catalogue: Catalogue) -> bool:
    return catalogue.names == catalogue.scoped_names and len(catalogue.cards) == len(catalogue.names)
