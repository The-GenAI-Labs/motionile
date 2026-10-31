import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Literal

from motionile.engine.ai.rag.document import DocumentBlock, ExtractedDocument
from motionile.engine.ai.rag.extract_markdown import parse_markdown
from motionile.engine.ai.rag.tokens import estimate_tokens

type UnitKind = Literal["heading", "text", "code"]

SENTENCE_BREAK: Final = re.compile(
    r"(?<=[.!?])\s+|(?<=[\N{IDEOGRAPHIC FULL STOP}\N{FULLWIDTH EXCLAMATION MARK}"
    r"\N{FULLWIDTH QUESTION MARK}\N{DEVANAGARI DANDA}])\s*|\n+"
)
HEADING_SEPARATOR: Final = " > "
MAX_HEADING_CHARACTERS: Final = 300
CODE_FLUSH_SHARE: Final = 0.6
CODE_FENCE_OVERHEAD: Final = 12
CHARACTERS_PER_SLICE_TOKEN: Final = 3
JOIN_TOKENS: Final = 1


@dataclass(frozen=True, slots=True)
class ChunkingConfig:
    target_tokens: int = 500
    overlap_ratio: float = 0.15
    min_chunk_ratio: float = 0.4
    max_code_tokens: int = 2_000

    def __post_init__(self) -> None:
        if self.target_tokens < 1 or self.max_code_tokens < self.target_tokens:
            raise ValueError("chunk sizes must be positive and the code limit must cover the target")
        if not 0 <= self.overlap_ratio < 1 or not 0 <= self.min_chunk_ratio <= 1:
            raise ValueError("chunk ratios must lie between zero and one")

    @property
    def overlap_tokens(self) -> int:
        return int(self.target_tokens * self.overlap_ratio)

    @property
    def min_chunk_tokens(self) -> int:
        return int(self.target_tokens * self.min_chunk_ratio)


@dataclass(frozen=True, slots=True)
class Chunk:
    position: int
    heading: str | None
    text: str
    token_count: int


@dataclass(frozen=True, slots=True)
class Unit:
    kind: UnitKind
    text: str
    tokens: int
    path: tuple[str, ...]


def hard_split(text: str, target_tokens: int) -> list[str]:
    pieces: list[str] = []
    remaining = text
    while remaining:
        size = min(len(remaining), max(1, target_tokens * CHARACTERS_PER_SLICE_TOKEN))
        while size > 1 and estimate_tokens(remaining[:size]) > target_tokens:
            size = max(1, size // 2)
        pieces.append(remaining[:size])
        remaining = remaining[size:]
    return pieces


def split_words(sentence: str, target_tokens: int) -> list[str]:
    pieces: list[str] = []
    current: list[str] = []
    for word in sentence.split(" "):
        if estimate_tokens(word) > target_tokens:
            if current:
                pieces.append(" ".join(current))
                current = []
            pieces.extend(hard_split(word, target_tokens))
            continue
        candidate = [*current, word]
        if current and estimate_tokens(" ".join(candidate)) > target_tokens:
            pieces.append(" ".join(current))
            current = [word]
        else:
            current = candidate
    if current:
        pieces.append(" ".join(current))
    return pieces


def split_text(text: str, target_tokens: int) -> list[str]:
    if estimate_tokens(text) <= target_tokens:
        return [text]
    sentences: list[str] = []
    for sentence in SENTENCE_BREAK.split(text):
        stripped = sentence.strip()
        if not stripped:
            continue
        if estimate_tokens(stripped) > target_tokens:
            sentences.extend(split_words(stripped, target_tokens))
        else:
            sentences.append(stripped)
    pieces: list[str] = []
    current = ""
    for sentence in sentences:
        candidate = f"{current} {sentence}" if current else sentence
        if current and estimate_tokens(candidate) > target_tokens:
            pieces.append(current)
            current = sentence
        else:
            current = candidate
    if current:
        pieces.append(current)
    return pieces


def fenced(code: str, language: str | None) -> str:
    return f"```{language or ''}\n{code}\n```"


def split_code(block: DocumentBlock, max_tokens: int) -> list[str]:
    whole = block.rendered()
    if estimate_tokens(whole) <= max_tokens:
        return [whole]
    budget = max_tokens - CODE_FENCE_OVERHEAD
    pieces: list[str] = []
    current: list[str] = []
    used = 0
    for line in block.text.split("\n"):
        for part in hard_split(line, budget) if estimate_tokens(line) > budget else [line]:
            cost = estimate_tokens(part) + 1
            if current and (used + cost > budget or (not part.strip() and used >= budget * CODE_FLUSH_SHARE)):
                pieces.append(fenced("\n".join(current).strip("\n"), block.language))
                current = []
                used = 0
            current.append(part)
            used += cost
    if "".join(current).strip():
        pieces.append(fenced("\n".join(current).strip("\n"), block.language))
    return pieces


def build_units(blocks: Sequence[DocumentBlock], config: ChunkingConfig) -> list[Unit]:
    units: list[Unit] = []
    stack: list[tuple[int, str]] = []
    for block in blocks:
        if not block.text.strip():
            continue
        if block.kind == "heading":
            while stack and stack[-1][0] >= block.level:
                stack.pop()
            stack.append((block.level, block.text))
            rendered = block.rendered()
            units.append(Unit("heading", rendered, estimate_tokens(rendered), tuple(text for _, text in stack)))
            continue
        path = tuple(text for _, text in stack)
        if block.kind == "code":
            units.extend(
                Unit("code", piece, estimate_tokens(piece), path) for piece in split_code(block, config.max_code_tokens)
            )
        else:
            units.extend(
                Unit("text", piece, estimate_tokens(piece), path)
                for piece in split_text(block.text, config.target_tokens)
            )
    return units


def unit_cost(unit: Unit) -> int:
    return unit.tokens + JOIN_TOKENS


def heading_of(path: tuple[str, ...]) -> str | None:
    if not path:
        return None
    return HEADING_SEPARATOR.join(path)[:MAX_HEADING_CHARACTERS]


class Packer:
    def __init__(self, config: ChunkingConfig) -> None:
        self.config = config
        self.chunks: list[Chunk] = []
        self.current: list[Unit] = []
        self.carried = 0
        self.tokens = 0
        self.fresh_tokens = 0

    def reset(self, carry: list[Unit]) -> None:
        self.current = list(carry)
        self.carried = len(carry)
        self.tokens = sum(unit_cost(unit) for unit in carry)
        self.fresh_tokens = 0

    def has_fresh_content(self) -> bool:
        return len(self.current) > self.carried

    def emit(self, units: list[Unit]) -> None:
        text = "\n\n".join(unit.text for unit in units)
        anchor = next((unit for unit in units if unit.kind != "heading"), units[0])
        self.chunks.append(Chunk(len(self.chunks), heading_of(anchor.path), text, estimate_tokens(text)))

    def split_dangling_headings(self) -> list[Unit]:
        dangling: list[Unit] = []
        while self.current and self.current[-1].kind == "heading":
            dangling.insert(0, self.current.pop())
        return dangling

    def overlap_for(self, emitted: list[Unit]) -> list[Unit]:
        budget = self.config.overlap_tokens
        carry: list[Unit] = []
        used = 0
        for unit in reversed(emitted):
            if unit.kind == "heading" or used + unit_cost(unit) > budget:
                break
            carry.insert(0, unit)
            used += unit_cost(unit)
        return carry

    def flush(self, *, overlap: bool, upcoming: int) -> None:
        dangling = self.split_dangling_headings()
        emitted = list(self.current)
        if emitted and self.has_fresh_content():
            self.emit(emitted)
        carry: list[Unit] = self.overlap_for(emitted) if overlap and emitted else []
        pending_tokens = sum(unit_cost(unit) for unit in dangling)
        if sum(unit_cost(unit) for unit in carry) + pending_tokens + upcoming > self.config.target_tokens:
            carry = []
        self.reset(carry)
        self.current.extend(dangling)
        self.tokens += pending_tokens
        self.fresh_tokens += pending_tokens

    def add(self, unit: Unit) -> None:
        if unit.kind == "heading" and self.fresh_tokens >= self.config.min_chunk_tokens:
            self.flush(overlap=False, upcoming=unit_cost(unit))
        elif self.current and self.tokens + unit_cost(unit) > self.config.target_tokens:
            self.flush(overlap=True, upcoming=unit_cost(unit))
        self.current.append(unit)
        self.tokens += unit_cost(unit)
        self.fresh_tokens += unit_cost(unit)

    def finish(self) -> tuple[Chunk, ...]:
        if self.current and self.has_fresh_content():
            self.emit(self.current)
        return tuple(self.chunks)


def chunk_document(document: ExtractedDocument, config: ChunkingConfig | None = None) -> tuple[Chunk, ...]:
    return chunk_blocks(document.blocks, config)


def chunk_blocks(blocks: Sequence[DocumentBlock], config: ChunkingConfig | None = None) -> tuple[Chunk, ...]:
    settings = config or ChunkingConfig()
    packer = Packer(settings)
    for unit in build_units(blocks, settings):
        packer.add(unit)
    return packer.finish()


def chunk_markdown(text: str, config: ChunkingConfig | None = None) -> tuple[Chunk, ...]:
    return chunk_blocks(parse_markdown(text), config)
