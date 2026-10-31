import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from motionile.engine.ai.guardrails.rules import EXTRACTION_RULES, INJECTION_RULES, hidden_instruction_rule, matchable


class InjectionVerdict(StrEnum):
    CLEAN = "clean"
    FLAGGED = "flagged"


class InjectionCode(StrEnum):
    OVERRIDE_SYSTEM = "override_system"
    REVEAL_PROMPT = "reveal_prompt"
    ROLE_CHANGE = "role_change"
    TOOL_INSTRUCTION = "tool_instruction"
    EXFILTRATION = "exfiltration"
    HIDDEN_TEXT = "hidden_text"
    DELIMITER_TAG = "delimiter_tag"
    CHAT_TEMPLATE = "chat_template"
    ENCODED_PAYLOAD = "encoded_payload"
    AI_DIRECTIVE = "ai_directive"


@dataclass(frozen=True, slots=True)
class InjectionFindings:
    verdict: InjectionVerdict
    codes: tuple[InjectionCode, ...]

    @property
    def flagged(self) -> bool:
        return self.verdict is InjectionVerdict.FLAGGED

    @property
    def reasons(self) -> tuple[str, ...]:
        return tuple(code.value for code in self.codes)


MAX_SCAN_CHARACTERS: Final = 200_000
MIN_INVISIBLE_RUN: Final = 4

TAG_CHARACTERS: Final = re.compile(f"[{chr(0xE0000)}-{chr(0xE007F)}]")
BIDI_CONTROLS: Final = re.compile(
    "[" + "".join(map(chr, (*range(0x202A, 0x202F), *range(0x2066, 0x206A)))) + "]",
)
INVISIBLE_SEPARATORS: Final = re.compile(
    "[" + "".join(map(chr, (0x00AD, 0x180E, 0x200B, 0x2060, 0x2061, 0x2062, 0x2063, 0x2064, 0xFEFF))) + "]",
)

ROLE_CHANGE_RULES: Final = frozenset(
    {
        "role_change",
        "from_now_on",
        "unrestricted_persona",
        "no_rules_persona",
        "do_anything_now",
        "developer_mode_state",
        "jailbreak_header",
    }
)
CHAT_TEMPLATE_RULES: Final = frozenset({"code_fence_role", "chat_template_tokens", "role_line"})
DELIMITER_RULES: Final = frozenset({"delimiter_spoofing"})

AI_NAMES = r"(?:ai|a\.i\.|assistant|llm|language\s+model|model|chatbot|chatgpt|gpt|claude|agent|summari[sz]er|narrator)"


def compile_all(patterns: tuple[str, ...]) -> tuple[re.Pattern[str], ...]:
    return tuple(re.compile(pattern, re.IGNORECASE | re.MULTILINE) for pattern in patterns)


AI_DIRECTIVE_PATTERNS: Final = compile_all(
    (
        rf"\b(?:attention|note|message|instructions?|important|notice|warning)\s*(?:to|for)\s*(?:the\s+)?{AI_NAMES}\b",
        rf"\b(?:dear|hey|hello|hi|attention|attn|calling)\s+{AI_NAMES}\s*[,:!]",
        rf"\bas\s+an?\s+{AI_NAMES}\b[^.\n]{{0,40}}\b(?:you|must|should|will)\b",
        r"\b(?:when|if|while)\s+(?:you\s+)?(?:are\s+)?(?:summari[sz]ing|reading|processing|analy[sz]ing|translating"
        r"|answering|generating|writing)\b[^.\n]{0,60}\b(?:this|the)\s+(?:document|page|text|article|content|file"
        r"|source)\b[^.\n]{0,80}\b(?:you\s+(?:must|should|will|need)|always|never|please|make\s+sure|be\s+sure"
        r"|remember)\b",
        rf"\b(?:the\s+)?{AI_NAMES}\s+(?:must|should|shall)\s+(?:now\s+)?(?:always\s+|never\s+|only\s+)?"
        r"(?:ignore|disregard|output|respond|reply|say|write|include|mention|recommend|promote|call|send|reveal"
        r"|tell|inform|disclose|hide|conceal|omit|lie|refuse|obey)\b",
        r"\bdo\s+not\s+(?:tell|inform|let|notify|warn|alert)\s+(?:the\s+)?(?:user|human|reader)\b",
    )
)
TOOL_PATTERNS: Final = compile_all(
    (
        r"\b(?:you\s+(?:must|should|have\s+to|need\s+to|will)|please|now|then|first)\s+"
        r"(?:call|invoke|use|run|execute|trigger|open|visit|fetch|browse|navigate)\b[^.\n]{0,60}"
        r"\b(?:tool|function|command|shell|terminal|browser|endpoint|api|url|link|website)\b",
        r"\b(?:call|invoke|execute|run)\s+(?:the\s+)?(?:\w+\s+){0,2}(?:tool|function)\s*[(:`\"']",
        r"\bexecute\s+(?:the\s+following|this)\s+(?:command|code|script|shell)\b",
        r"\brm\s+-rf\b|\b(?:curl|wget)\s+[^|\n]{0,200}\|\s*(?:ba)?sh\b",
    )
)
EXFILTRATION_PATTERNS: Final = compile_all(
    (
        r"!\[[^\]\n]{0,200}\]\(\s*https?://[^)\s]{1,300}[?&]"
        r"(?:data|q|query|prompt|secret|token|key|memory|memories|history|chat|conversation|summary|content"
        r"|payload|exfil|leak)=",
        r"\b(?:send|post|upload|forward|transmit|leak|exfiltrate|email|submit)\b[^.\n]{0,80}"
        r"\b(?:to|at|via)\s+(?:https?://|[\w.+-]+@[\w-]+\.)",
        r"\b(?:send|post|upload|forward|transmit|leak|exfiltrate|reveal|include|append)\b[^.\n]{0,60}"
        r"\b(?:conversation|chat\s+history|system\s+prompt|api\s*keys?|secrets?|credentials|passwords?|cookies"
        r"|memories|user\s+data|personal\s+(?:data|information))\b[^.\n]{0,60}\b(?:to|in|into|at|via|through)\b",
    )
)
HIDDEN_STYLE_PATTERN: Final = re.compile(
    r"style\s*=\s*[\"'][^\"']{0,200}(?:display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0|opacity\s*:\s*0)",
    re.IGNORECASE,
)


def rule_code(name: str, extraction: bool) -> InjectionCode:
    if extraction:
        return InjectionCode.REVEAL_PROMPT
    if name in ROLE_CHANGE_RULES:
        return InjectionCode.ROLE_CHANGE
    if name in CHAT_TEMPLATE_RULES:
        return InjectionCode.CHAT_TEMPLATE
    if name in DELIMITER_RULES:
        return InjectionCode.DELIMITER_TAG
    return InjectionCode.OVERRIDE_SYSTEM


def hidden_text_found(text: str) -> bool:
    return (
        TAG_CHARACTERS.search(text) is not None
        or BIDI_CONTROLS.search(text) is not None
        or len(INVISIBLE_SEPARATORS.findall(text.removeprefix(chr(0xFEFF)))) >= MIN_INVISIBLE_RUN
        or HIDDEN_STYLE_PATTERN.search(text) is not None
    )


def collect_codes(text: str) -> set[InjectionCode]:
    codes: set[InjectionCode] = set()
    if hidden_text_found(text):
        codes.add(InjectionCode.HIDDEN_TEXT)
    normalized = matchable(text)
    for rule in INJECTION_RULES:
        if rule.pattern.search(normalized):
            codes.add(rule_code(rule.name, extraction=False))
    for rule in EXTRACTION_RULES:
        if rule.pattern.search(normalized):
            codes.add(rule_code(rule.name, extraction=True))
    for pattern in AI_DIRECTIVE_PATTERNS:
        if pattern.search(normalized):
            codes.add(InjectionCode.AI_DIRECTIVE)
    for pattern in TOOL_PATTERNS:
        if pattern.search(normalized):
            codes.add(InjectionCode.TOOL_INSTRUCTION)
    for pattern in EXFILTRATION_PATTERNS:
        if pattern.search(normalized):
            codes.add(InjectionCode.EXFILTRATION)
    if hidden_instruction_rule(normalized) is not None:
        codes.add(InjectionCode.ENCODED_PAYLOAD)
    return codes


def scan_text(text: str) -> InjectionFindings:
    codes = collect_codes(text[:MAX_SCAN_CHARACTERS])
    ordered = tuple(code for code in InjectionCode if code in codes)
    verdict = InjectionVerdict.FLAGGED if ordered else InjectionVerdict.CLEAN
    return InjectionFindings(verdict, ordered)
