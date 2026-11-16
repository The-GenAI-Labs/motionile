import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.skill_archives import InProcessArchiveInspector
from tests.fakes.user_skills_store import EPOCH, FakeAssets, UserSkillWorld

from motionile.core.clock import FrozenClock
from motionile.engine.ai.guardrails import GuardResult, InputKind
from motionile.engine.ai.guardrails.policy import PolicyCode
from motionile.engine.ai.llm.embeddings import FakeEmbedder
from motionile.engine.ai.llm.models import CallContext, LlmCall, LlmResult, LlmUsage
from motionile.engine.ai.ports import ActivePrompt
from motionile.engine.ai.prompts import load_prompt_sources
from motionile.modules.audit import AuditContext, AuditEvent
from motionile.modules.skills import review_service as review_module
from motionile.modules.skills import scan_runner as runner_module
from motionile.modules.skills import user_service as service_module
from motionile.modules.skills.models import EMBEDDING_DIMENSIONS
from motionile.modules.skills.review_service import ReviewDeps, SkillReviewService
from motionile.modules.skills.scan_runner import ScanDeps, SkillScanRunner
from motionile.modules.skills.scanner import SkillScanDecision, SkillScanner
from motionile.modules.skills.screening import RASTER_KINDS, SkillTextVerdict
from motionile.modules.skills.user_schemas import SkillDraft
from motionile.modules.skills.user_service import UserSkillDeps, UserSkillsService
from motionile.modules.skills.validation_gate import VALIDATION_GATE, ValidationGate
from motionile.modules.skills.validator import ValidatedFile

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures" / "skills"
USER = UUID("01939a5e-0000-7000-8000-0000000000b1")
OTHER = UUID("01939a5e-0000-7000-8000-0000000000b2")
ADMIN = UUID("01939a5e-0000-7000-8000-0000000000b3")
CONTEXT = AuditContext()


@dataclass
class FixedSettings:
    limit: int = 30
    versions: int = 50
    storage: int = 52428800

    async def max_per_user(self, session: AsyncSession) -> int:
        del session
        return self.limit

    async def max_versions_per_skill(self, session: AsyncSession) -> int:
        del session
        return self.versions

    async def max_bytes_per_user(self, session: AsyncSession) -> int:
        del session
        return self.storage


class ScriptedScanLlm:
    def __init__(self) -> None:
        self.decisions: list[SkillScanDecision] = []
        self.calls: list[LlmCall] = []

    async def generate[OutputT: BaseModel](self, call: LlmCall, output: type[OutputT]) -> LlmResult[OutputT]:
        del output
        self.calls.append(call)
        decision = self.decisions.pop(0) if self.decisions else SkillScanDecision(verdict="clean")
        usage = LlmUsage("fake", "fake/scan", 10, 5, 0, 0)
        return LlmResult(output=cast("OutputT", decision), usage=usage, attempts=1, fallback_used=False)


class StaticPrompts:
    async def active(self, key: str) -> ActivePrompt:
        source = next(item for item in load_prompt_sources() if item.key == key)
        return ActivePrompt(key, uuid4(), source.version, source.body, "mo-canary-test", source.variables)


@dataclass
class ScriptedGuard:
    refusal: PolicyCode | None = None
    checked: list[str] = field(default_factory=list[str])

    async def check(self, text: str, context: CallContext, kind: InputKind) -> GuardResult:
        del context, kind
        self.checked.append(text)
        return GuardResult.refuse(self.refusal) if self.refusal is not None else GuardResult.allow()


@dataclass
class RecordingSkillScreen:
    archive_error: Exception | None = None
    image_error: Exception | None = None
    text_verdict: SkillTextVerdict = field(default_factory=lambda: SkillTextVerdict("allowed"))
    archives: list[tuple[UUID, int]] = field(default_factory=list[tuple[UUID, int]])
    images: list[tuple[UUID, str]] = field(default_factory=list[tuple[UUID, str]])
    texts: list[tuple[UUID, UUID, str]] = field(default_factory=list[tuple[UUID, UUID, str]])

    async def screen_archive(self, user_id: UUID, data: bytes) -> None:
        self.archives.append((user_id, len(data)))
        if self.archive_error is not None:
            raise self.archive_error

    async def screen_images(self, user_id: UUID, files: Sequence[ValidatedFile]) -> None:
        self.images.extend((user_id, item.path) for item in files if item.kind in RASTER_KINDS)
        if self.image_error is not None and any(item.kind in RASTER_KINDS for item in files):
            raise self.image_error

    async def check(self, user_id: UUID, version_id: UUID, text: str) -> SkillTextVerdict:
        self.texts.append((user_id, version_id, text))
        return self.text_verdict


@dataclass
class UserHarness:
    world: UserSkillWorld
    assets: FakeAssets
    llm: ScriptedScanLlm
    guard: ScriptedGuard
    scanner: SkillScanner
    service: UserSkillsService
    runner: SkillScanRunner
    review: SkillReviewService
    clock: FrozenClock
    enqueued: list[UUID] = field(default_factory=list[UUID])
    audit: list[AuditEvent] = field(default_factory=list[AuditEvent])
    screen: RecordingSkillScreen = field(default_factory=RecordingSkillScreen)
    archives: InProcessArchiveInspector = field(default_factory=InProcessArchiveInspector)

    async def create(self, draft: SkillDraft, user_id: UUID = USER) -> UUID:
        detail = await self.service.create(user_id, draft, CONTEXT)
        return detail.id

    async def scan_all(self) -> list[str]:
        outcomes: list[str] = []
        while self.enqueued:
            outcomes.append((await self.runner.scan(self.enqueued.pop(0))).value)
        return outcomes


def make_user_harness(
    monkeypatch: pytest.MonkeyPatch,
    limit: int = 30,
    *,
    versions: int = 50,
    storage: int = 52428800,
    gate: ValidationGate | None = None,
) -> UserHarness:
    world = UserSkillWorld()
    assets = FakeAssets(world)
    llm = ScriptedScanLlm()
    guard = ScriptedGuard()
    embedder = FakeEmbedder(dimensions=EMBEDDING_DIMENSIONS)
    scanner = SkillScanner(llm, StaticPrompts(), guard, embedder)
    clock = FrozenClock(EPOCH)
    enqueued: list[UUID] = []
    audit: list[AuditEvent] = []
    screen = RecordingSkillScreen()
    inspector = InProcessArchiveInspector()

    async def record_audit(session: object, event: AuditEvent, context: AuditContext | None = None) -> None:
        del session, context
        audit.append(event)

    for module in (service_module, runner_module, review_module):
        monkeypatch.setattr(module, "record_audit", record_audit)
    service = UserSkillsService(
        UserSkillDeps(
            transaction=world.transaction,
            store_factory=world.store,
            assets=assets,
            storage=world.storage,
            clock=clock,
            settings=FixedSettings(limit, versions, storage),
            enqueue_scan=lambda _session, version_id: enqueued.append(version_id),
            screen=screen,
            archives=inspector,
            gate=gate or VALIDATION_GATE,
        )
    )
    runner = SkillScanRunner(
        ScanDeps(
            transaction=world.transaction,
            store_factory=world.store,
            scanner=scanner,
            storage=world.storage,
            clock=clock,
            text_screen=screen,
        )
    )
    review = SkillReviewService(
        ReviewDeps(transaction=world.transaction, store_factory=world.store, scanner=scanner, clock=clock)
    )
    return UserHarness(
        world, assets, llm, guard, scanner, service, runner, review, clock, enqueued, audit, screen, inspector
    )


def draft(name: str = "my-skill", **changes: Any) -> SkillDraft:
    values: dict[str, Any] = {
        "name": name,
        "description": "Explains how to pace kinetic text.",
        "layer": "visual",
        "body": "# Pacing\n\nReveal one term at a time and hold it for a beat.\n",
    }
    values.update(changes)
    return SkillDraft.model_validate(values)


def load_case(path: str) -> tuple[bytes, list[tuple[str, bytes]]]:
    folder = FIXTURES / path
    skill_md = (folder / "SKILL.md").read_bytes()
    files = [
        (item.relative_to(folder).as_posix(), item.read_bytes())
        for item in sorted(folder.rglob("*"))
        if item.is_file() and item.name != "SKILL.md"
    ]
    return skill_md, files


def manifest() -> dict[str, Any]:
    return cast("dict[str, Any]", json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8")))


def cases(kind: str) -> Sequence[dict[str, Any]]:
    return cast("list[dict[str, Any]]", manifest()[kind])
