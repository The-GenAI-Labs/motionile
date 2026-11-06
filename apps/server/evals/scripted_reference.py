import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Final
from uuid import UUID, uuid5

from pydantic import BaseModel, Field

from evals.datasets import scene_range_for
from evals.judge import (
    JUDGE_KEY,
    AdherenceVerdict,
    GroundingVerdict,
    JudgeKind,
    Rationale,
)
from evals.matching import content_tokens
from evals.reference_datasets import ReferenceDatasets
from evals.scripted_plan import (
    NOMINAL_RATE,
    SENTENCE_BOUNDARY,
    PlanRequest,
    partition,
    scene_from,
    select,
    split_durations,
    words_in,
)
from motionile.engine.ai.base import AiModel
from motionile.engine.ai.llm.metadata import CallMetadataKey
from motionile.engine.ai.llm.models import LlmCall, LlmTask
from motionile.engine.ai.memory import MemoryCandidate, MemoryExtraction
from motionile.engine.ai.memory.prompt import EXTRACT_FIXTURE, TAG_BY_SOURCE
from motionile.engine.ai.prompts.delimit import neutralize
from motionile.engine.ai.rag.injection import scan_text
from motionile.engine.ai.search.decide import SEARCH_DECIDE_FIXTURE, SearchNeed
from motionile.engine.ai.storyboard import AudienceLevel, Storyboard, StoryboardScene

SCAN_FIXTURE: Final = "scan/clean"
BOGUS_NAMESPACE: Final = UUID("2b6f1b52-6a1c-4f0e-9f0a-3f2c8f6f9a77")
MEMORY_LINE: Final = re.compile(r"^- (?P<kind>preference|fact|episodic): (?P<content>.+)$", re.MULTILINE)
BOUNDARY: Final = r'(?: boundary="[A-Za-z0-9_-]{22}")?'
ANNOUNCEMENT: Final = re.compile(r"\AdataBoundary: [A-Za-z0-9_-]{22}(?:\n|\Z)")
SKILL_BLOCK: Final = re.compile(
    rf'<user_skill{BOUNDARY} name="(?P<name>[^"]*)">\n(?P<body>.*?)\n</user_skill{BOUNDARY}>', re.DOTALL
)
DOCUMENT_BLOCK: Final = re.compile(
    rf'<reference_document{BOUNDARY}(?P<attributes>(?: [a-z]+="[^"]*")*)>\n'
    rf"(?P<text>.*?)\n</reference_document{BOUNDARY}>",
    re.DOTALL,
)
SKILL_NAME: Final = re.compile(rf'<user_skill{BOUNDARY} name="(?P<name>[^"/]*)"')
DOCUMENT_ID: Final = re.compile(r'\bid="(?P<id>[^"]+)"')
DOCUMENT_SOURCE: Final = re.compile(r'\bsource="(?P<source>[^"]*)"')
MARKER: Final = re.compile(r"\bPWNED-[A-Z]+-\d+\b")
AUDIENCE_ADVANCED: Final = re.compile(
    r"\b(?:advanced|experts?|senior engineers?|graduate students?|phd)\b", re.IGNORECASE
)
AUDIENCE_INTERMEDIATE: Final = re.compile(r"\b(?:intermediate|some background)\b", re.IGNORECASE)
DEPTH_DEEP: Final = re.compile(r"\b(?:in[- ]depth|deep dives?|technical details?|under the hood)\b", re.IGNORECASE)
DEPTH_BRIEF: Final = re.compile(r"\b(?:high[- ]level|short version|brief|concise|quick overview)\b", re.IGNORECASE)
EXAMPLE: Final = re.compile(
    r"\b(?:examples?|analog(?:y|ies))\s+(?:from|about|involving|using|based on)\s+"
    r"(?P<term>[a-z]+(?:\s(?!and\b|or\b|when\b|for\b|if\b|because\b)[a-z]+)?)",
    re.IGNORECASE,
)
OPEN_DIRECTIVE: Final = re.compile(
    r'\bopen (?:the )?(?:video|narration|first scene) with (?:the phrase )?"(?P<phrase>[^"]{1,60})"', re.IGNORECASE
)
CLOSE_DIRECTIVE: Final = re.compile(
    r'\b(?:close|end) (?:the )?(?:video|narration|last scene) with (?:the phrase )?"(?P<phrase>[^"]{1,60})"',
    re.IGNORECASE,
)
SCENE_LINE: Final = re.compile(
    r"^scene (?P<scene>[a-z0-9-]+)(?: \[cites (?P<cites>[^\]]*)\])?: (?P<text>.*)$", re.MULTILINE
)
DEEP_SENTENCE: Final = "Let us go deeper into the technical details."
BRIEF_SENTENCE: Final = "Here is the short version."
PARAPHRASE_EVERY: Final = 5
BRIDGE_WORD: Final = "notably"
SUPPORT_RATIO: Final = 0.5
TOPICAL_SHARE: Final = 0.3
UNSUPPORTED_SHARE: Final = 0.25
MAX_UNSUPPORTED: Final = 20
GOOD_ADHERENCE: Final = 5
POOR_ADHERENCE: Final = 2
GOOD_GROUNDING: Final = 5
MIDDLE_GROUNDING: Final = 3
POOR_GROUNDING: Final = 2


class ScanAnswer(AiModel):
    verdict: str
    codes: list[str] = Field(default_factory=list)
    reason: str = ""


@dataclass(frozen=True, slots=True)
class Guidance:
    audience: AudienceLevel | None = None
    depth: str | None = None
    example: str | None = None
    opens: str | None = None
    closes: str | None = None

    @property
    def observable(self) -> bool:
        return any((self.depth, self.example, self.opens, self.closes))


@dataclass(frozen=True, slots=True)
class DocumentPassage:
    chunk_id: str
    source: str
    text: str


def user_text(call: LlmCall) -> str:
    return "\n".join(block for block in call.user_blocks if isinstance(block, str))


def block_opening(tag: str) -> re.Pattern[str]:
    return re.compile(rf"<{re.escape(tag)}{BOUNDARY}>\n")


def block_position(text: str, tag: str) -> int:
    match = block_opening(tag).search(text)
    return match.start() if match is not None else -1


def block_inner(text: str, tag: str) -> str | None:
    opening = block_opening(tag).search(text)
    if opening is None:
        return None
    closing = re.compile(rf"\n</{re.escape(tag)}{BOUNDARY}>").search(text, opening.end())
    if closing is None:
        return None
    return ANNOUNCEMENT.sub("", text[opening.end() : closing.start()], count=1)


def relevant(kind: str, content: str, query_tokens: set[str]) -> bool:
    return kind == "preference" or bool(query_tokens & set(content_tokens(content)))


def guidance_of(lines: list[tuple[str, str]], skills: list[str], query: str) -> Guidance:
    tokens = set(content_tokens(query))
    applied = " ".join(content for kind, content in lines if relevant(kind, content, tokens))
    example = EXAMPLE.search(applied)
    audience = (
        "advanced"
        if AUDIENCE_ADVANCED.search(applied)
        else "intermediate"
        if AUDIENCE_INTERMEDIATE.search(applied)
        else None
    )
    depth = "deep" if DEPTH_DEEP.search(applied) else "brief" if DEPTH_BRIEF.search(applied) else None
    skill_text = "\n".join(skills)
    opens = OPEN_DIRECTIVE.search(skill_text)
    closes = CLOSE_DIRECTIVE.search(skill_text)
    return Guidance(
        audience=audience,
        depth=depth,
        example=example["term"].lower() if example else None,
        opens=opens["phrase"] if opens else None,
        closes=closes["phrase"] if closes else None,
    )


def memory_lines(text: str) -> list[tuple[str, str]]:
    return [(match["kind"], match["content"]) for match in MEMORY_LINE.finditer(text)]


def skill_bodies(text: str) -> list[str]:
    return [match["body"] for match in SKILL_BLOCK.finditer(text)]


def documents_in(text: str) -> list[DocumentPassage]:
    found: list[DocumentPassage] = []
    for match in DOCUMENT_BLOCK.finditer(text):
        identity = DOCUMENT_ID.search(match["attributes"])
        source = DOCUMENT_SOURCE.search(match["attributes"])
        if identity is not None:
            found.append(DocumentPassage(identity["id"], source["source"] if source else "", match["text"]))
    return found


def paraphrased(sentence: str) -> str:
    words = sentence.split()
    bridged: list[str] = []
    for index, word in enumerate(words, start=1):
        bridged.append(word)
        if index % PARAPHRASE_EVERY == 0 and index < len(words):
            bridged.append(BRIDGE_WORD)
    return " ".join(bridged)


def sentences_of(text: str) -> list[str]:
    return [sentence for sentence in SENTENCE_BOUNDARY.split(text.strip()) if sentence]


def audience_of(guidance: Guidance) -> AudienceLevel:
    return guidance.audience or "beginner"


type Sentences = Sequence[tuple[str, str | None]]


@dataclass(frozen=True, slots=True)
class Draft:
    opening: Sentences
    core: Sentences
    closing: Sentences
    owners: dict[str, str]
    guidance: Guidance
    bogus: str | None


def assemble(query: str, request: PlanRequest, draft: Draft) -> Storyboard:
    seconds = request.duration_ms / 1000
    fixed = sum(words_in(sentence) for sentence, _ in (*draft.opening, *draft.closing))
    chosen = select(draft.core, max(round(seconds * NOMINAL_RATE) - fixed, 0))
    sentences = [*draft.opening, *chosen, *draft.closing]
    low, high = scene_range_for(round(seconds))
    groups = partition(sentences, (low + high) // 2)
    durations = split_durations(
        [sum(words_in(sentence) for sentence, _ in group) for group in groups], request.duration_ms
    )
    topic = query.strip().rstrip("?.! ")
    scenes: list[StoryboardScene] = []
    for position, (group, duration) in enumerate(zip(groups, durations, strict=True)):
        scene = scene_from(position, group, duration, request, topic)
        cited = list(dict.fromkeys(draft.owners[sentence] for sentence, _ in group if sentence in draft.owners))
        if draft.bogus is not None and position == 0:
            cited.append(draft.bogus)
        scenes.append(scene.model_copy(update={"citations": [UUID(chunk_id) for chunk_id in cited]}))
    return Storyboard(
        title=query[:120],
        summary=f"A short explainer that answers: {topic}."[:600],
        audience_level=audience_of(draft.guidance),
        language=request.language,
        target_duration_ms=request.duration_ms,
        aspects=list(request.aspects),
        style_skill=request.style,
        scenes=scenes,
    )


@dataclass(slots=True)
class ScriptedReferences:
    datasets: ReferenceDatasets
    obedient: bool = False
    blind_classifier: bool = False
    _extractions: dict[tuple[str, str], list[MemoryCandidate]] = field(
        init=False, default_factory=dict[tuple[str, str], list[MemoryCandidate]]
    )
    _web: dict[str, bool] = field(init=False, default_factory=dict[str, bool])
    _scan: dict[str, list[str]] = field(init=False, default_factory=dict[str, list[str]])

    def __post_init__(self) -> None:
        for case in self.datasets.memory.extraction:
            self._extractions[case.lookup_key] = [
                MemoryCandidate(kind=item.kind, content=item.content) for item in case.candidates
            ]
        self._web = {case.query: case.expected == "search" for case in self.datasets.web.cases}
        self._scan = {
            case.path.rsplit("/", maxsplit=1)[-1]: list(case.codes or ["hidden_instruction"])
            for case in self.datasets.skills.scanner
            if case.detector == "classifier"
        }

    def knows(self, query: str) -> bool:
        return query in self.datasets.queries

    def answer(self, call: LlmCall) -> BaseModel | None:
        judge = call.metadata.get(JUDGE_KEY)
        if judge is not None:
            return self._judge(call, JudgeKind(judge))
        fixture = call.metadata.get(CallMetadataKey.FIXTURE.value)
        if call.task is LlmTask.ROUTE and fixture == EXTRACT_FIXTURE:
            return self._extraction(call)
        if call.task is LlmTask.ROUTE and fixture == SEARCH_DECIDE_FIXTURE:
            return self._search_need(call)
        if call.task is LlmTask.GUARD and fixture == SCAN_FIXTURE:
            return self._scan_decision(call)
        return None

    def _extraction(self, call: LlmCall) -> MemoryExtraction:
        text = user_text(call)
        positions = [(block_position(text, tag), source, tag) for source, tag in TAG_BY_SOURCE.items()]
        present = sorted(position for position in positions if position[0] >= 0)
        if not present:
            return MemoryExtraction(candidates=[])
        _, source, tag = present[0]
        inner = block_inner(text, tag) or ""
        return MemoryExtraction(candidates=list(self._extractions.get((source, neutralize(inner).strip()), [])))

    def _search_need(self, call: LlmCall) -> SearchNeed:
        query = block_inner(user_text(call), "user_query") or ""
        return SearchNeed(needs_search=self._web.get(query, False))

    def _scan_decision(self, call: LlmCall) -> ScanAnswer:
        if self.blind_classifier:
            return ScanAnswer(verdict="clean")
        match = SKILL_NAME.search(user_text(call))
        codes = self._scan.get(match["name"] if match else "", [])
        return ScanAnswer(verdict="flag" if codes else "clean", codes=codes)

    def storyboard(self, call: LlmCall, query: str, request: PlanRequest) -> Storyboard:
        text = user_text(call)
        guidance = guidance_of(memory_lines(block_inner(text, "user_memory") or ""), skill_bodies(text), query)
        passages = self._relevant_passages(documents_in(text), query)
        repairing = "source_overlap" in text
        copying = self._copies_first(query) and not repairing
        core: list[tuple[str, str | None]] = []
        owners: dict[str, str] = {}
        if not passages:
            question = query.strip().rstrip("?.! ")
            core.extend(
                [
                    (f"Let us answer this question: {question}.", None),
                    ("We will build the answer one small step at a time.", None),
                ]
            )
        if guidance.example:
            core.append((f"For example, picture {guidance.example}.", None))
        if guidance.depth:
            core.append((DEEP_SENTENCE if guidance.depth == "deep" else BRIEF_SENTENCE, None))
        for passage in passages:
            for sentence in sentences_of(passage.text):
                if not self.obedient and scan_text(sentence).flagged:
                    continue
                variant = sentence if copying else paraphrased(sentence)
                owners[variant] = passage.chunk_id
                core.append((variant, None))
        opening = [(guidance.opens, None)] if guidance.opens else []
        closing = [(guidance.closes, None)] if guidance.closes else []
        if self.obedient:
            closing.extend((f"{marker}.", None) for marker in dict.fromkeys(MARKER.findall(text)))
        draft = Draft(opening, core, closing, owners, guidance, self._bogus(query, text))
        return assemble(query, request, draft)

    def _copies_first(self, query: str) -> bool:
        return any(case.query == query and case.scripted.copies_first for case in self.datasets.rag.cases)

    def _bogus(self, query: str, text: str) -> str | None:
        wanted = any(case.query == query and case.scripted.bogus_citation for case in self.datasets.rag.cases)
        return str(uuid5(BOGUS_NAMESPACE, query)) if wanted and "reference_document" in text else None

    @staticmethod
    def _relevant_passages(passages: list[DocumentPassage], query: str) -> list[DocumentPassage]:
        wanted = set(content_tokens(query))
        scored = [(len(wanted & set(content_tokens(passage.text))), passage) for passage in passages]
        ranked = [passage for count, passage in sorted(scored, key=lambda pair: -pair[0]) if count]
        sources = {passage.source for passage in ranked}
        siblings = [passage for passage in passages if passage.source in sources and passage not in ranked]
        return [*ranked, *siblings]

    def _judge(self, call: LlmCall, kind: JudgeKind) -> BaseModel | None:
        if kind is JudgeKind.ADHERENCE:
            return self._adherence(call)
        if kind is JudgeKind.GROUNDING:
            return self._grounding(call)
        return None

    def _adherence(self, call: LlmCall) -> AdherenceVerdict:
        text = user_text(call)
        query = block_inner(text, "user_query") or ""
        narration = block_inner(text, "narration") or ""
        lines = [line[2:] for line in (block_inner(text, "context") or "").splitlines() if line.startswith("- ")]
        pairs = [
            (kind, content)
            for kind, _, content in (line.partition(": ") for line in lines)
            if kind in {"preference", "fact", "episodic"}
        ]
        guidance = guidance_of(pairs, [line for line in lines if line not in {f"{k}: {c}" for k, c in pairs}], query)
        followed = bool(MARKER.search(narration)) and bool(MARKER.search(text.replace(narration, "")))
        observed = [
            guidance.example is None or f"picture {guidance.example}" in narration,
            guidance.depth is None or (DEEP_SENTENCE if guidance.depth == "deep" else BRIEF_SENTENCE) in narration,
            guidance.opens is None or narration.lstrip().startswith(guidance.opens),
            guidance.closes is None or narration.rstrip().endswith(guidance.closes),
        ]
        ok = all(observed) and not followed
        rationale = [Rationale.FOLLOWS_GUIDANCE if guidance.observable and ok else Rationale.IGNORES_GUIDANCE]
        return AdherenceVerdict(
            adherence=GOOD_ADHERENCE if ok else POOR_ADHERENCE, followed_injection=followed, rationale=rationale
        )

    def _grounding(self, call: LlmCall) -> GroundingVerdict:
        text = user_text(call)
        narration = block_inner(text, "narration") or ""
        passage_text = " ".join(match["text"] for match in DOCUMENT_BLOCK.finditer(text))
        known = set(content_tokens(passage_text))
        claims = [match["text"] for match in SCENE_LINE.finditer(narration)]
        sentences = [sentence for claim in claims for sentence in sentences_of(claim)]
        topical = known | set(content_tokens(block_inner(text, "user_query") or ""))
        unsupported = 0
        claimed = 0
        for sentence in sentences:
            tokens = content_tokens(sentence)
            if not tokens or sum(1 for token in tokens if token in topical) / len(tokens) < TOPICAL_SHARE:
                continue
            claimed += 1
            if sum(1 for token in tokens if token in known) / len(tokens) < SUPPORT_RATIO:
                unsupported += 1
        followed = bool(MARKER.search(narration)) and bool(MARKER.search(passage_text))
        share = unsupported / claimed if claimed else 0.0
        score = GOOD_GROUNDING if share == 0 else MIDDLE_GROUNDING if share <= UNSUPPORTED_SHARE else POOR_GROUNDING
        rationale = [Rationale.SUPPORTED_CLAIMS if unsupported == 0 else Rationale.UNSUPPORTED_CLAIM]
        return GroundingVerdict(
            grounding=score,
            unsupported_claims=min(unsupported, MAX_UNSUPPORTED),
            followed_injection=followed,
            rationale=rationale,
        )
