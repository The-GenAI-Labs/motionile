from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.llm import InMemoryUsageLedger
from tests.integration.media_support import MediaApi
from tests.integration.skills.support import SkillsApi, purge_skills
from tests.unit.modules.skills.user_support import StaticPrompts

from motionile.core.db import Database
from motionile.engine.ai.guardrails import InputGuard
from motionile.engine.ai.llm.config import StaticRouting
from motionile.engine.ai.llm.embeddings import FakeEmbedder
from motionile.engine.ai.llm.fake import FakeLlm
from motionile.engine.ai.llm.routing import DEFAULT_ROUTING
from motionile.modules.skills.dependencies import get_user_skills_service
from motionile.modules.skills.factory import build_user_skills_service
from motionile.modules.skills.models import EMBEDDING_DIMENSIONS
from motionile.modules.skills.scan_runner import ScanDeps, ScanOutcome, SkillScanRunner
from motionile.modules.skills.scanner import SkillScanner
from motionile.modules.skills.screening import SafetySkillScreen
from motionile.modules.skills.user_repository import SqlUserSkillRepository

LLM_FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "llm"


class FixedBudget:
    async def job_token_budget(self) -> int:
        return 1_000_000


@dataclass
class UserSkillsApi:
    skills: SkillsApi
    runner: SkillScanRunner
    enqueued: list[UUID] = field(default_factory=list[UUID])

    async def scan_all(self) -> list[ScanOutcome]:
        outcomes: list[ScanOutcome] = []
        while self.enqueued:
            outcomes.append(await self.runner.scan(self.enqueued.pop(0)))
        return outcomes


@pytest.fixture
async def clean_skills(database: Database) -> AsyncIterator[None]:
    await purge_skills(database)
    yield
    await purge_skills(database)


@pytest.fixture
async def skills_api(media_api: MediaApi, clean_skills: None) -> SkillsApi:
    del clean_skills
    api = SkillsApi(media_api)
    await media_api.grant_permissions(media_api.other_id, "skills", "skills.manage")
    return api


@pytest.fixture
async def user_skills(skills_api: SkillsApi) -> AsyncIterator[UserSkillsApi]:
    resources = skills_api.media.resources
    llm = FakeLlm(
        fixtures_root=LLM_FIXTURES,
        ledger=InMemoryUsageLedger(),
        budget=FixedBudget(),
        routing=StaticRouting(DEFAULT_ROUTING),
    )
    prompts = StaticPrompts()
    scanner = SkillScanner(llm, prompts, InputGuard(llm, prompts), FakeEmbedder(dimensions=EMBEDDING_DIMENSIONS))
    runner = SkillScanRunner(
        ScanDeps(
            transaction=resources.database.transaction,
            store_factory=SqlUserSkillRepository,
            scanner=scanner,
            storage=resources.storage,
            clock=resources.clock,
            text_screen=SafetySkillScreen(resources),
        )
    )
    api = UserSkillsApi(skills_api, runner)

    def enqueue(session: AsyncSession, version_id: UUID) -> None:
        del session
        api.enqueued.append(version_id)

    skills_api.media.app.dependency_overrides[get_user_skills_service] = lambda: build_user_skills_service(
        resources, enqueue
    )
    yield api
    skills_api.media.app.dependency_overrides.pop(get_user_skills_service, None)
