from contextlib import asynccontextmanager
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.unit.engine.ai.support import ScriptedClient, StaticPrompts

from motionile.engine.ai.articles import ARTICLE_STAGE
from motionile.engine.ai.captions import CAPTION_STAGE, CaptionOutput
from motionile.engine.ai.llm.models import CallContext, LlmTask, LlmUsage, UsageLedger
from motionile.modules.credits import UsageEntry
from motionile.modules.publishing import captions_llm
from motionile.modules.publishing.captions_llm import LlmPostEngine, PostUsageLedger, usage_key

USAGE = LlmUsage(
    provider="anthropic",
    model="claude-haiku",
    input_tokens=120,
    output_tokens=40,
    cached_input_tokens=0,
    cost_micros_usd=900,
)


@asynccontextmanager
async def transaction():
    yield AsyncSession()


@pytest.fixture
def recorded(monkeypatch: pytest.MonkeyPatch) -> list[UsageEntry]:
    entries: list[UsageEntry] = []

    async def record(session: AsyncSession, entry: UsageEntry) -> object:
        del session
        entries.append(entry)
        return uuid4()

    monkeypatch.setattr(captions_llm, "record_usage", record)
    return entries


@pytest.mark.parametrize("stage", [CAPTION_STAGE, ARTICLE_STAGE])
async def test_a_call_is_recorded_with_its_stage_job_and_publication(recorded: list[UsageEntry], stage: str) -> None:
    user, job, publication = uuid4(), uuid4(), uuid4()
    ledger = PostUsageLedger(transaction, publication)

    await ledger.record(CallContext(user, job, stage, "captions:key:0"), LlmTask.CAPTION, USAGE)

    (entry,) = recorded
    assert (entry.user_id, entry.job_id, entry.publication_id, entry.stage) == (user, job, publication, stage)
    assert (entry.provider, entry.model, entry.input_tokens, entry.output_tokens) == (
        "anthropic",
        "claude-haiku",
        120,
        40,
    )
    assert entry.cost_micros_usd == 900
    assert entry.credits == 0


async def test_a_call_without_a_publication_is_still_recorded(recorded: list[UsageEntry]) -> None:
    await PostUsageLedger(transaction, None).record(
        CallContext(uuid4(), uuid4(), CAPTION_STAGE, "k"), LlmTask.CAPTION, USAGE
    )

    assert recorded[0].publication_id is None


def test_the_key_is_stable_per_call_and_different_between_calls() -> None:
    assert usage_key("a") == usage_key("a")
    assert usage_key("a") != usage_key("b")
    assert usage_key("a").startswith("post:")
    assert len(usage_key("a")) <= 120


async def test_the_ledger_does_not_charge_credits(recorded: list[UsageEntry]) -> None:
    async def none_used(session: AsyncSession, job_id: UUID) -> int:
        del session, job_id
        return 0

    ledger = PostUsageLedger(transaction, uuid4(), none_used)

    assert await ledger.tokens_used(uuid4()) == 0
    await ledger.record(CallContext(uuid4(), uuid4(), CAPTION_STAGE, "k"), LlmTask.CAPTION, USAGE)
    assert recorded[0].credits == 0


async def test_the_engine_builds_a_generator_whose_client_records_to_the_requested_publication(
    recorded: list[UsageEntry],
) -> None:
    publication = uuid4()
    ledgers: list[UsageLedger] = []

    def build_client(ledger: UsageLedger) -> ScriptedClient:
        ledgers.append(ledger)
        return ScriptedClient(CaptionOutput.model_validate({"caption": "x"}))

    engine = LlmPostEngine(transaction, build_client, StaticPrompts())

    engine.captions(publication)
    engine.articles(None)

    assert len(ledgers) == 2
    await ledgers[0].record(CallContext(uuid4(), uuid4(), CAPTION_STAGE, "k1"), LlmTask.CAPTION, USAGE)
    await ledgers[1].record(CallContext(uuid4(), uuid4(), ARTICLE_STAGE, "k2"), LlmTask.ARTICLE, USAGE)
    assert [entry.publication_id for entry in recorded] == [publication, None]
