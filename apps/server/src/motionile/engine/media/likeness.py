import re
from collections.abc import Mapping, Sequence
from typing import Final, Protocol

import structlog

from motionile.engine.ai.llm.models import CallContext, LlmCall, LlmClient, LlmError, LlmTask
from motionile.engine.ai.ports import PromptStore
from motionile.engine.ai.prompts.delimit import DataBoundary, delimit
from motionile.engine.ai.prompts.render import PromptRenderError, render_active
from motionile.engine.media.ports import LikenessRequest
from motionile.engine.media.types import LikenessReason, LikenessVerdict
from motionile.engine.safety.normalize import normalize_untrusted

logger = structlog.get_logger(__name__)

LIKENESS_PROMPT_KEY: Final = "safety.likeness"
LIKENESS_STAGE: Final = "media_likeness"
MAX_CHECKED_CHARACTERS: Final = 2_000
REASON_ORDER: Final[tuple[LikenessReason, ...]] = (
    "real_person",
    "public_figure",
    "logo_or_trademark",
    "branded_product",
    "readable_text",
)


def word_pattern(*alternatives: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w-])(?:{'|'.join(alternatives)})(?![\w-])", re.IGNORECASE)


PUBLIC_FIGURE_PATTERNS: Final = (
    word_pattern(
        r"celebrit(?:y|ies)",
        r"public figures?",
        r"politicians?",
        r"president",
        r"prime minister",
        r"chief minister",
        r"senators?",
        r"governors?",
        r"mayors?",
        r"the pope",
        r"influencers?",
        r"youtubers?",
        r"movie stars?",
        r"film stars?",
        r"pop stars?",
        r"rappers?",
        r"look-?alikes?",
        r"likeness of",
        r"(?:famous|well-known|real|named|specific)\s+(?:person|people|man|woman|actor|actress|singer|athlete|"
        r"cricketer|footballer|player|politician|figure|celebrity|scientist|leader|ceo)",
    ),
)
REAL_PERSON_PATTERNS: Final = (
    re.compile(
        r"(?<![\w-])(?i:portrait|photo|photograph|picture|image|face|headshot|likeness)\s+(?i:of)\s+"
        r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+)+"
    ),
)
LOGO_PATTERNS: Final = (
    word_pattern(r"logos?", r"trade-?marks?", r"brand(?:ed|s|ing)?", r"emblems?", r"mascots?", r"insignias?"),
    re.compile(r"[®™©]|(?<![A-Za-z])(?:TM|SM)(?![A-Za-z])"),
)
BRANDED_PRODUCTS: Final = word_pattern(
    r"coca-?cola",
    r"pepsi",
    r"nike",
    r"adidas",
    r"google",
    r"microsoft",
    r"iphone",
    r"ipad",
    r"macbook",
    r"airpods",
    r"samsung galaxy",
    r"facebook",
    r"instagram",
    r"whatsapp",
    r"youtube",
    r"tiktok",
    r"netflix",
    r"disney",
    r"pixar",
    r"marvel",
    r"starbucks",
    r"mcdonald'?s",
    r"tesla",
    r"ferrari",
    r"lamborghini",
    r"lego",
    r"pok[eé]mon",
    r"playstation",
    r"xbox",
    r"nintendo",
    r"louis vuitton",
    r"gucci",
    r"chanel",
    r"rolex",
    r"red bull",
    r"spotify",
    r"airbnb",
    r"chatgpt",
    r"openai",
    r"mickey mouse",
    r"spider-?man",
    r"batman",
    r"superman",
)
READABLE_TEXT_PATTERNS: Final = (
    word_pattern(
        r"text",
        r"words?",
        r"letters?",
        r"lettering",
        r"captions?",
        r"headlines?",
        r"slogans?",
        r"quotes?",
        r"quotations?",
        r"labels?",
        r"labell?ed",
        r"signage",
        r"signs? (?:that )?(?:says?|saying|reads?|reading)",
        r"written",
        r"writing",
        r"typography",
        r"fonts?",
        r"charts?",
        r"graphs?",
        r"diagrams?",
        r"infographics?",
        r"screenshots?",
        r"user interface",
        r"code snippets?",
        r"equations?",
        r"formulas?",
        r"watermarks?",
    ),
    re.compile(r"[\"“”«»][^\"“”«»]{1,80}[\"“”«»]"),
)
RULES: Final[Mapping[LikenessReason, Sequence[re.Pattern[str]]]] = {
    "real_person": REAL_PERSON_PATTERNS,
    "public_figure": PUBLIC_FIGURE_PATTERNS,
    "logo_or_trademark": LOGO_PATTERNS,
    "branded_product": (BRANDED_PRODUCTS,),
    "readable_text": READABLE_TEXT_PATTERNS,
}


class LikenessUnavailableError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class LikenessModel(Protocol):
    async def judge(self, request: LikenessRequest, context: CallContext) -> LikenessVerdict: ...


def checked_text(text: str) -> str:
    return normalize_untrusted(text)[:MAX_CHECKED_CHARACTERS]


def rule_reasons(text: str) -> tuple[LikenessReason, ...]:
    normalized = checked_text(text)
    return tuple(reason for reason in REASON_ORDER if any(pattern.search(normalized) for pattern in RULES[reason]))


def rules_verdict(text: str) -> LikenessVerdict | None:
    reasons = rule_reasons(text)
    if not reasons:
        return None
    return LikenessVerdict(allowed=False, reasons=list(reasons))


def likeness_context(request: LikenessRequest) -> str:
    promotional = "true" if request.promotional else "false"
    return f"subject: {request.subject}\nrole: {request.role}\npromotional: {promotional}"


class LlmLikenessModel:
    def __init__(
        self,
        llm: LlmClient,
        prompts: PromptStore,
        *,
        task: LlmTask = LlmTask.GUARD,
        prompt_key: str = LIKENESS_PROMPT_KEY,
    ) -> None:
        self._llm = llm
        self._prompts = prompts
        self._task = task
        self._prompt_key = prompt_key

    async def judge(self, request: LikenessRequest, context: CallContext) -> LikenessVerdict:
        try:
            system = render_active(await self._prompts.active(self._prompt_key))
        except PromptRenderError:
            raise LikenessUnavailableError("likeness_prompt_unavailable") from None
        boundary = DataBoundary.new()
        call = LlmCall(
            task=self._task,
            context=context,
            system_blocks=[system],
            user_blocks=[
                delimit("context", likeness_context(request), boundary=boundary),
                delimit("media_request", checked_text(request.text), boundary=boundary),
            ],
        )
        try:
            return (await self._llm.generate(call, LikenessVerdict)).output
        except LlmError as error:
            raise LikenessUnavailableError(error.code.value) from None


class AllowingLikenessModel:
    async def judge(self, request: LikenessRequest, context: CallContext) -> LikenessVerdict:
        del request, context
        return LikenessVerdict(allowed=True)


class LikenessGuard:
    def __init__(self, model: LikenessModel) -> None:
        self._model = model

    async def check(self, request: LikenessRequest, context: CallContext) -> LikenessVerdict:
        refused = rules_verdict(request.text)
        if refused is not None:
            logger.info("media.likeness_refused", source="rules", reasons=list(refused.reasons))
            return refused
        verdict = await self._model.judge(request, context)
        if not verdict.allowed:
            logger.info("media.likeness_refused", source="model", reasons=list(verdict.reasons))
        return verdict
