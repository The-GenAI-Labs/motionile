from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.storage.base import Storage
from motionile.engine.ai.ports import LoadedSkill, SkillLayer, SkillSummary
from motionile.engine.ai.rag.tokens import estimate_tokens
from motionile.engine.ai.scenes.style_tokens import StyleTokenError, parse_style_tokens
from motionile.engine.ai.skills.loader import token_count_for
from motionile.modules.skills.prompt_text import assemble_text, reference_rank
from motionile.modules.skills.user_domain import KIND_BY_CONTENT_TYPE, LOAD_CHARACTER_CAP, PROMPT_CONTENT_TYPES
from motionile.modules.skills.user_repository import (
    CandidateRow,
    PinRow,
    SqlUserSkillRepository,
    StoredFile,
    Transaction,
    UserStoreFactory,
)

logger = structlog.get_logger(__name__)

LAYER_LIMITS: Final[Mapping[SkillLayer, int]] = MappingProxyType(
    {SkillLayer.STYLE: 1, SkillLayer.VISUAL: 3, SkillLayer.DOMAIN: 2, SkillLayer.FORMAT: 1}
)
PASSED: Final = "passed"


class PinFailureCode(StrEnum):
    NOT_FOUND = "pin_not_found"
    DISABLED = "pin_disabled"
    NOT_READY = "pin_not_ready"
    DUPLICATE = "pin_duplicate"
    SYSTEM_STYLE = "pin_system_style"
    SYSTEM_FORMAT = "pin_system_format"
    STYLE_LIMIT = "pin_style_limit"
    VISUAL_LIMIT = "pin_visual_limit"
    DOMAIN_LIMIT = "pin_domain_limit"
    FORMAT_LIMIT = "pin_format_limit"
    BUDGET_EXCEEDED = "pin_token_budget"


LIMIT_CODES: Final[Mapping[SkillLayer, PinFailureCode]] = MappingProxyType(
    {
        SkillLayer.STYLE: PinFailureCode.STYLE_LIMIT,
        SkillLayer.VISUAL: PinFailureCode.VISUAL_LIMIT,
        SkillLayer.DOMAIN: PinFailureCode.DOMAIN_LIMIT,
        SkillLayer.FORMAT: PinFailureCode.FORMAT_LIMIT,
    }
)


@dataclass(frozen=True, slots=True)
class PinFailure:
    code: PinFailureCode
    skill_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class ResolvedPin:
    skill_id: UUID
    version_id: UUID
    slug: str
    layer: SkillLayer
    token_count: int
    is_user: bool


@dataclass(frozen=True, slots=True)
class PinValidation:
    pins: tuple[ResolvedPin, ...]
    failure: PinFailure | None = None
    total_tokens: int = 0

    @property
    def ok(self) -> bool:
        return self.failure is None


@dataclass(frozen=True, slots=True)
class UserSkillCandidate:
    skill_id: UUID
    summary: SkillSummary


def summary_of(row: CandidateRow) -> SkillSummary:
    return SkillSummary(
        slug=row.slug,
        name=row.name,
        description=row.description,
        layer=SkillLayer(row.layer),
        version_id=row.version_id,
        token_count=token_count_for(row.body_length),
        similarity=row.similarity,
    )


def prompt_characters(body_length: int, file_chars: int) -> int:
    return min(body_length + file_chars, LOAD_CHARACTER_CAP)


SYSTEM_PIN_REFUSALS: Final[Mapping[SkillLayer, PinFailureCode]] = MappingProxyType(
    {SkillLayer.STYLE: PinFailureCode.SYSTEM_STYLE, SkillLayer.FORMAT: PinFailureCode.SYSTEM_FORMAT}
)


def resolve_system(row: PinRow, layer: SkillLayer) -> ResolvedPin | PinFailure:
    refusal = SYSTEM_PIN_REFUSALS.get(layer)
    if refusal is not None:
        return PinFailure(refusal, row.skill_id)
    if row.version_id is None:
        return PinFailure(PinFailureCode.NOT_FOUND, row.skill_id)
    return ResolvedPin(row.skill_id, row.version_id, row.slug, layer, token_count_for(row.body_length), False)


def resolve(row: PinRow) -> ResolvedPin | PinFailure:
    layer = SkillLayer(row.layer)
    if row.system:
        return resolve_system(row, layer)
    if not row.is_enabled:
        return PinFailure(PinFailureCode.DISABLED, row.skill_id)
    if row.version_id is None or row.scan_status != PASSED:
        return PinFailure(PinFailureCode.NOT_READY, row.skill_id)
    tokens = token_count_for(prompt_characters(row.body_length, row.file_chars))
    return ResolvedPin(row.skill_id, row.version_id, row.slug, layer, tokens, True)


def limit_failure(pins: Sequence[ResolvedPin]) -> PinFailure | None:
    for layer, limit in LAYER_LIMITS.items():
        if sum(pin.layer is layer for pin in pins) > limit:
            return PinFailure(LIMIT_CODES[layer])
    return None


def evaluate_pins(rows: Mapping[UUID, PinRow], pinned_ids: Sequence[UUID], token_budget: int) -> PinValidation:
    if len(set(pinned_ids)) != len(pinned_ids):
        duplicate = next(item for item in pinned_ids if pinned_ids.count(item) > 1)
        return PinValidation((), PinFailure(PinFailureCode.DUPLICATE, duplicate))
    pins: list[ResolvedPin] = []
    for skill_id in pinned_ids:
        row = rows.get(skill_id)
        resolved = resolve(row) if row is not None else PinFailure(PinFailureCode.NOT_FOUND, skill_id)
        if isinstance(resolved, PinFailure):
            return PinValidation((), resolved)
        pins.append(resolved)
    total = sum(pin.token_count for pin in pins)
    failure = limit_failure(pins) or (PinFailure(PinFailureCode.BUDGET_EXCEEDED) if total > token_budget else None)
    return PinValidation(tuple(pins), failure, total)


async def validate_pins(
    session: AsyncSession, user_id: UUID, pinned_ids: Sequence[UUID], token_budget: int
) -> PinValidation:
    rows = {row.skill_id: row for row in await SqlUserSkillRepository(session).pin_rows(user_id, pinned_ids)}
    return evaluate_pins(rows, pinned_ids, token_budget)


def file_rank(item: StoredFile) -> tuple[int, str]:
    return reference_rank(KIND_BY_CONTENT_TYPE[item.content_type], item.path)


class UserSkillCatalog:
    def __init__(self, transaction: Transaction, storage: Storage, store_factory: UserStoreFactory) -> None:
        self._transaction = transaction
        self._storage = storage
        self._store_factory = store_factory

    async def candidates(
        self, user_id: UUID, layer: SkillLayer, embedding: Sequence[float], limit: int
    ) -> list[UserSkillCandidate]:
        async with self._transaction() as session:
            rows = await self._store_factory(session).nearest(user_id, layer.value, embedding, limit)
        return [UserSkillCandidate(row.skill_id, summary_of(row)) for row in rows]

    async def by_ids(self, user_id: UUID, ids: Sequence[UUID]) -> list[UserSkillCandidate]:
        async with self._transaction() as session:
            rows = await self._store_factory(session).by_ids(user_id, list(dict.fromkeys(ids)))
        return [UserSkillCandidate(row.skill_id, summary_of(row)) for row in rows]

    async def load(self, user_id: UUID, version_ids: Sequence[UUID]) -> list[LoadedSkill]:
        wanted = list(dict.fromkeys(version_ids))
        async with self._transaction() as session:
            store = self._store_factory(session)
            rows = await store.loadable(user_id, wanted)
            files = {row.candidate.version_id: await store.files_of(user_id, row.candidate.version_id) for row in rows}
        loaded: list[LoadedSkill] = []
        for row in rows:
            text = assemble_text(row.body, await self._reference_texts(files[row.candidate.version_id]))
            tokens = self._tokens(row.candidate, row.tokens)
            if tokens is None:
                continue
            loaded.append(
                LoadedSkill(
                    summary=summary_of(row.candidate), body=text, tokens=tokens, token_count=estimate_tokens(text)
                )
            )
        return loaded

    @staticmethod
    def _tokens(candidate: CandidateRow, declarations: str) -> dict[str, str] | None:
        if SkillLayer(candidate.layer) is not SkillLayer.STYLE:
            return {}
        try:
            return dict(parse_style_tokens(declarations, slug=candidate.slug).properties)
        except StyleTokenError:
            logger.warning("skills.user_style_tokens_invalid", skill_id=str(candidate.skill_id))
            return None

    async def _reference_texts(self, files: Sequence[StoredFile]) -> list[tuple[str, str]]:
        texts: list[tuple[str, str]] = []
        for item in sorted((item for item in files if item.content_type in PROMPT_CONTENT_TYPES), key=file_rank):
            data = b"".join([chunk async for chunk in self._storage.get(item.storage_key)])
            texts.append((item.path, data.decode("utf-8", errors="replace")))
        return texts
