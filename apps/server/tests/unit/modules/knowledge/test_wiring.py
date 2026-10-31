from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any, cast
from uuid import UUID

import pytest
from procrastinate import App
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.knowledge import KnowledgeWorld, StaticRuntime
from tests.fakes.voices import FakeKeyValue
from tests.unit.modules.knowledge.support import OTHER, USER

from motionile.core.ids import new_id
from motionile.core.redis import RedisStore
from motionile.core.tasks.app import registered_task_app
from motionile.engine.ai.llm.models import CallContext, LlmTask, LlmUsage
from motionile.modules.credits import UsageEntry
from motionile.modules.knowledge import runtime as runtime_module
from motionile.modules.knowledge.domain import KnowledgeLimits, RetrievalLimits
from motionile.modules.knowledge.hooks import source_record
from motionile.modules.knowledge.models import RagChunk
from motionile.modules.knowledge.runtime import PlatformRuntimeSettings, as_boolean, as_integer
from motionile.modules.knowledge.usage import KEY_PREFIX, RecordedUsageLedger, usage_key
from motionile.modules.knowledge.views import preview_view, source_view
from motionile.modules.platform import SETTINGS


def schedules_of(app: App) -> dict[str, str]:
    registry: dict[tuple[str, str], Any] = vars(app.periodic_registry)["periodic_tasks"]
    return {entry.task.name: entry.cron for entry in registry.values()}


def queues_of(app: App) -> dict[str, str]:
    registered: dict[str, Any] = vars(app)["tasks"]
    return {name: task.queue for name, task in registered.items()}


def test_the_knowledge_tasks_are_registered_on_the_default_queue_and_the_sweeper_is_scheduled() -> None:
    app = registered_task_app()

    assert queues_of(app)["motionile:knowledge.ingest_source"] == "default"
    assert queues_of(app)["motionile:knowledge.purge_expired_web_sources"] == "default"
    assert schedules_of(app)["motionile:knowledge.purge_expired_web_sources"] == "43 * * * *"


class DefaultsOnly:
    def __init__(self, session: AsyncSession, redis: object) -> None:
        del session, redis

    async def setting_value(self, key: str) -> object:
        return SETTINGS[key].default


async def test_runtime_limits_read_the_registered_settings_and_their_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runtime_module, "PlatformService", DefaultsOnly)
    runtime = PlatformRuntimeSettings(cast("RedisStore", FakeKeyValue()))
    session = AsyncSession()

    assert await runtime.limits(session) == KnowledgeLimits(
        max_sources_per_user=50,
        max_chunks_per_user=20_000,
        max_upload_bytes=20_971_520,
        max_pages=200,
        max_characters=400_000,
        url_timeout_seconds=15,
        url_max_bytes=5_242_880,
        domain_rate_limit_per_minute=6,
    )
    assert await runtime.retrieval(session) == RetrievalLimits(token_budget=3000, top_k=8, rerank_enabled=False)
    assert await runtime.web_retention_days(session) == 30
    assert await runtime.max_web_results(session) == 5
    assert await StaticRuntime().limits(session) == await runtime.limits(session)


def test_settings_of_the_wrong_type_are_rejected() -> None:
    with pytest.raises(TypeError, match="not an integer"):
        as_integer("knowledge.max_pages", True)
    with pytest.raises(TypeError, match="not an integer"):
        as_integer("knowledge.max_pages", "5")
    with pytest.raises(TypeError, match="not a boolean"):
        as_boolean("rag.rerank_enabled", 1)
    assert as_boolean("rag.rerank_enabled", True) is True


async def test_usage_records_are_keyed_by_the_call_so_a_retry_never_double_counts() -> None:
    recorded: list[UsageEntry] = []
    job_id = new_id()

    async def record(session: AsyncSession, entry: UsageEntry) -> UUID:
        del session
        recorded.append(entry)
        return new_id()

    @asynccontextmanager
    async def transaction() -> AsyncGenerator[AsyncSession]:
        yield AsyncSession()

    ledger = RecordedUsageLedger(transaction, record)
    context = CallContext(user_id=USER, job_id=job_id, stage="embed", call_key="knowledge:abc:def:0:embed:0")
    usage = LlmUsage("fake", "fake-embedding", 120, 0, 0, 0)

    await ledger.record(context, LlmTask.ROUTE, usage)
    await ledger.record(context, LlmTask.ROUTE, usage)

    first, second = recorded
    assert first.key == second.key == usage_key(context.call_key)
    assert first.key.startswith(KEY_PREFIX)
    assert "knowledge:abc" not in first.key
    assert (first.user_id, first.job_id, first.stage, first.provider, first.model) == (
        USER,
        job_id,
        "embed",
        "fake",
        "fake-embedding",
    )
    assert (first.input_tokens, first.output_tokens) == (120, 0)
    assert usage_key("a") != usage_key("b")


def test_source_views_hide_internal_columns() -> None:
    world = KnowledgeWorld()
    source = world.add_source(USER, asset_id=new_id(), kind="document", uri=None, content_sha256=b"x" * 32)

    dumped = source_view(source).model_dump(by_alias=True)

    assert set(dumped) == {
        "id",
        "kind",
        "title",
        "uri",
        "status",
        "errorCode",
        "error",
        "contentType",
        "byteSize",
        "chunkCount",
        "tokenCount",
        "fetchedAt",
        "createdAt",
        "updatedAt",
    }


def test_previews_report_the_next_offset_only_when_more_passages_follow() -> None:
    world = KnowledgeWorld()
    source = world.add_source(USER, chunk_count=3)

    def chunk(position: int) -> RagChunk:
        return RagChunk(
            id=new_id(),
            source_id=source.id,
            user_id=USER,
            position=position,
            heading=None,
            content=f"text {position}",
            token_count=5,
            flagged=position == 1,
            embedding=[],
            model="m",
        )

    more = preview_view(source, [chunk(0), chunk(1), chunk(2)], 0, 2)
    last = preview_view(source, [chunk(2)], 2, 2)
    empty = preview_view(source, [], 5, 2)

    assert [item.position for item in more.items] == [0, 1]
    assert more.items[1].flagged
    assert more.next_offset == 2
    assert last.next_offset is None
    assert (empty.items, empty.next_offset) == ([], None)


def test_export_records_carry_metadata_and_text_but_no_storage_details() -> None:
    world = KnowledgeWorld()
    source = world.add_source(OTHER, asset_id=new_id(), kind="document", uri=None, title="Notes", chunk_count=2)

    record = source_record(source, "first\n\nsecond")

    assert record["text"] == "first\n\nsecond"
    assert record["title"] == "Notes"
    assert record["chunk_count"] == 2
    assert not {"asset_id", "storage_key", "content_sha256"} & set(record)
