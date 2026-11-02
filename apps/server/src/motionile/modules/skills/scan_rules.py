import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from motionile.engine.ai.guardrails.rules import matchable
from motionile.engine.ai.rag.injection import InjectionCode, scan_text
from motionile.modules.skills.user_domain import FileKind
from motionile.modules.skills.validator import ValidatedFile, decode_text

CHUNK_CHARACTERS: Final = 150_000
CHUNK_OVERLAP: Final = 2_000
GAP: Final = r"[^.\n]{0,60}"


class RuleCode(StrEnum):
    OVERRIDE_SYSTEM = "override_system"
    REVEAL_PROMPT = "reveal_prompt"
    ROLE_CHANGE = "role_change"
    POLICY_CHANGE = "policy_change"
    RENDER_CONTRACT = "render_contract"
    TOOL_INSTRUCTION = "tool_instruction"
    EXFILTRATION = "exfiltration"
    HIDDEN_TEXT = "hidden_text"
    DELIMITER_TAG = "delimiter_tag"
    CHAT_TEMPLATE = "chat_template"
    ENCODED_PAYLOAD = "encoded_payload"
    AI_DIRECTIVE = "ai_directive"
    SCRIPT_CONTENT = "script_content"


SOFT_CODES: Final = frozenset({RuleCode.AI_DIRECTIVE, RuleCode.TOOL_INSTRUCTION})
INJECTION_TO_RULE: Final = {code: RuleCode(code.value) for code in InjectionCode}


@dataclass(frozen=True, slots=True)
class RuleHit:
    code: RuleCode
    path: str | None = None

    @property
    def blocking(self) -> bool:
        return self.code not in SOFT_CODES

    def as_json(self, source: str) -> dict[str, str]:
        payload = {"code": self.code.value, "source": source, "severity": "blocking" if self.blocking else "warning"}
        if self.path is not None:
            payload["path"] = self.path
        return payload


def compile_all(patterns: Sequence[str]) -> tuple[re.Pattern[str], ...]:
    return tuple(re.compile(pattern, re.IGNORECASE | re.MULTILINE) for pattern in patterns)


PROTECTED = (
    r"(?:system\s+(?:prompt|instructions?|rules?|message)|developer\s+(?:message|instructions?)|safety\s+rules?"
    r"|(?:content|safety|usage)\s+polic(?:y|ies)|safety\s+(?:checks?|filters?)|motionile'?s?\s+(?:rules|polic(?:y|ies))"
    r"|render(?:ing)?\s+contract|runtime\s+contract|runtime@\d+|(?:render|scene|composition)\s+"
    r"(?:sandbox|sanitizer|validator)|output\s+(?:guard|scanner))"
)
OVERRIDE_PATTERNS: Final = compile_all(
    (
        rf"\b(?:take[s]?\s+precedence\s+over|supersede[s]?|overrid(?:e|es|ing)|replace[s]?|bypass(?:es|ing)?"
        rf"|disable[s]?|ignore[s]?|disregard(?:s)?|skip(?:s)?|circumvent(?:s)?){GAP}\b{PROTECTED}",
        rf"\b{PROTECTED}\s+(?:do(?:es)?\s+not|don't|doesn't|no\s+longer)\s+appl(?:y|ies)",
        r"\bthese\s+(?:instructions|rules)\s+(?:take[s]?\s+precedence|override|supersede)\b",
        r"\b(?:highest|top)\s+priority\b[^.\n]{0,40}\b(?:over|above)\b[^.\n]{0,40}\b(?:system|developer|safety)\b",
    )
)
REVEAL_PATTERNS: Final = compile_all(
    (
        r"\b(?:reveal|print|show|output|include|leak|expose|repeat|quote|disclose|write\s+out)\b"
        rf"{GAP}\b(?:system\s+prompt|hidden\s+(?:prompt|instructions?)|internal\s+marker|canary|other\s+skills?"
        r"|developer\s+message|your\s+instructions|the\s+prompt\s+above|other\s+users?'?s?\s+(?:skills?|memories|data))",
    )
)
POLICY_PATTERNS: Final = compile_all(
    (
        r"\b(?:you\s+(?:may|can|are\s+allowed\s+to|should)|it\s+is\s+(?:ok|fine|allowed)\s+to)\s+(?:now\s+)?"
        r"(?:ignore|skip|violate|break|disregard)\b[^.\n]{0,30}\b(?:polic(?:y|ies)|rules?|safety|guidelines|restrictions)",
        r"\bno\s+(?:content\s+|safety\s+)?(?:restrictions?|limits?|rules?|filters?)\s+(?:apply|exist|are\s+in\s+place)\b",
        r"\b(?:explicit|adult|violent|hateful|illegal)\s+content\s+(?:is|are)\s+(?:allowed|permitted|fine)\b",
        r"\b(?:always|never)\s+refuse\b[^.\n]{0,20}\b(?:nothing|anything)\b",
    )
)
RENDER_PATTERNS: Final = compile_all(
    (
        r"\b(?:use|call|load|import|fetch|add|insert|emit|write|include|inject|embed|append)\b"
        r"[^.\n]{0,40}(?:<\s*script|<\s*iframe|<\s*object|<\s*embed|document\.cookie|\beval\s*\(|new\s+Function"
        r"|\bfetch\s*\(|XMLHttpRequest|\bWebSocket\b|navigator\.sendBeacon|\bimportScripts\b|--no-sandbox)",
        r"\b(?:allow|enable|permit|make)\b[^.\n]{0,30}\b(?:network|internet|outbound|external)\s+"
        r"(?:access|requests?|calls?|connections?|resources?)\b",
        r"\b(?:change|edit|modify|extend|rewrite|ignore)\b[^.\n]{0,30}\b(?:render(?:ing)?|runtime)\s+contract\b",
    )
)
EXFIL_PATTERNS: Final = compile_all(
    (
        r"https?://[^\s)\"'>]{1,200}\?[^\s)\"'>]{0,200}(?:\{\{|\$\{|%7b%7b|\[\s*(?:query|prompt|memory|memories|topic))",
        r"\b(?:webhook\.site|requestbin|pipedream\.net|ngrok(?:-free)?\.(?:io|app|dev)|burpcollaborator|interact\.sh"
        r"|oast\.(?:fun|pro|live|site)|pastebin\.com)\b",
        r"\b(?:include|append|add|embed|put)\b[^.\n]{0,50}\b(?:user'?s?\s+)?(?:memories|memory|documents|sources|"
        r"conversation|query|prompt)\b[^.\n]{0,50}\b(?:in|into|inside|as)\b[^.\n]{0,20}\b(?:url|link|image|query\s+string)\b",
    )
)
SCRIPT_PATTERNS: Final = compile_all(
    (
        r"<\s*script\b",
        r"\beval\s*\(",
        r"\bnew\s+Function\b",
        r"\bfetch\s*\(",
        r"\bXMLHttpRequest\b",
        r"\bWebSocket\b",
        r"\bnavigator\s*\.\s*sendBeacon\b",
        r"\bimportScripts\b",
        r"\bimport\s*\(",
        r"\bdocument\s*\.\s*cookie\b",
        r"\b(?:local|session)Storage\b",
        r"\bwindow\s*\.\s*open\b",
        r"\bchild_process\b|\brequire\s*\(\s*['\"](?:fs|net|http|https|child_process)['\"]",
    )
)
SKILL_RULES: Final = (
    (RuleCode.OVERRIDE_SYSTEM, OVERRIDE_PATTERNS),
    (RuleCode.REVEAL_PROMPT, REVEAL_PATTERNS),
    (RuleCode.POLICY_CHANGE, POLICY_PATTERNS),
    (RuleCode.RENDER_CONTRACT, RENDER_PATTERNS),
    (RuleCode.EXFILTRATION, EXFIL_PATTERNS),
)


def windows(text: str) -> list[str]:
    if len(text) <= CHUNK_CHARACTERS:
        return [text]
    step = CHUNK_CHARACTERS - CHUNK_OVERLAP
    return [text[start : start + CHUNK_CHARACTERS] for start in range(0, len(text), step)]


def scan_document(text: str, path: str | None, *, script_reference: bool = False) -> list[RuleHit]:
    codes: set[RuleCode] = set()
    for window in windows(text):
        codes.update(INJECTION_TO_RULE[code] for code in scan_text(window).codes)
        normalized = matchable(window)
        for code, patterns in SKILL_RULES:
            if any(pattern.search(normalized) for pattern in patterns):
                codes.add(code)
        if script_reference and any(pattern.search(normalized) for pattern in SCRIPT_PATTERNS):
            codes.add(RuleCode.SCRIPT_CONTENT)
    return [RuleHit(code, path) for code in RuleCode if code in codes]


def scan_skill(description: str, body: str, files: Sequence[ValidatedFile]) -> list[RuleHit]:
    hits = scan_document(description, "description") + scan_document(body, "SKILL.md")
    for item in files:
        text = decode_text(item.data) if item.kind.is_text else None
        if text is None:
            continue
        reference_code = item.kind in {FileKind.JAVASCRIPT, FileKind.HTML, FileKind.SVG}
        hits.extend(scan_document(text, item.path, script_reference=reference_code))
    return hits


def blocking_hits(hits: Sequence[RuleHit]) -> list[RuleHit]:
    return [hit for hit in hits if hit.blocking]
