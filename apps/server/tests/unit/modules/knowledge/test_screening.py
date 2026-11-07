import sys

import pytest
from tests.fakes.settings import make_settings
from tests.unit.engine.ai.rag.documents import LONG_PARAGRAPH
from tests.unit.modules.knowledge.support import USER, Harness, build_harness
from tests.unit.modules.knowledge.test_ingest import add_url, run, serve
from tests.unit.modules.knowledge.test_retrieval import EMBEDDING, passage

from motionile.core.errors import ValidationAppError
from motionile.core.ids import new_id
from motionile.modules.knowledge.screening import parse_process_for
from motionile.modules.knowledge.search_repository import RankedChunk
from motionile.modules.knowledge.upload import DocumentUpload

MARKDOWN = ("# Notes\n\n" + "\n\n".join(f"## Topic {index}\n\n{LONG_PARAGRAPH}" for index in range(4))).encode()


def first_chunk_text(harness: Harness) -> str:
    source_id = next(iter(harness.world.chunks))
    return harness.world.chunks[source_id][0].content


async def test_an_upload_is_screened_before_anything_is_stored() -> None:
    harness = build_harness()
    harness.screening.refused_documents = True

    with pytest.raises(ValidationAppError) as raised:
        await harness.service.add_document(USER, DocumentUpload(MARKDOWN, "Notes"))

    assert raised.value.code == "upload_malware_detected"
    assert harness.screening.documents == [(USER, len(MARKDOWN))]
    assert harness.storage.objects == {}
    assert harness.world.sources == {}
    assert harness.enqueued == []


async def test_a_clean_upload_is_screened_and_queued() -> None:
    harness = build_harness()

    await harness.service.add_document(USER, DocumentUpload(MARKDOWN, "Notes"))

    assert harness.screening.documents == [(USER, len(MARKDOWN))]
    assert len(harness.enqueued) == 1


async def test_library_chunks_are_screened_and_keep_the_screened_ids() -> None:
    harness = build_harness()
    serve(harness)

    source = await run(harness, add_url(harness))

    assert source.status == "ready"
    assert harness.screening.batches == [(None, False, source.chunk_count)]
    stored = [chunk.id for chunk in harness.world.chunks[source.id]]
    assert stored == harness.screening.screened_ids


async def test_refused_chunks_are_dropped_from_the_source() -> None:
    probe_harness = build_harness()
    serve(probe_harness)
    probe = await run(probe_harness, add_url(probe_harness))
    refused = first_chunk_text(probe_harness)
    harness = build_harness()
    harness.screening.dropped_texts = frozenset({refused})
    serve(harness)

    source = await run(harness, add_url(harness))

    contents = [chunk.content for chunk in harness.world.chunks[source.id]]
    assert source.status == "ready"
    assert refused not in contents
    assert len(contents) == probe.chunk_count - 1


async def test_a_chunk_refused_only_as_an_injection_is_kept_and_flagged() -> None:
    probe_harness = build_harness()
    serve(probe_harness)
    probe = await run(probe_harness, add_url(probe_harness))
    marked = first_chunk_text(probe_harness)
    harness = build_harness()
    harness.screening.flagged_texts = frozenset({marked})
    serve(harness)

    source = await run(harness, add_url(harness))

    chunks = harness.world.chunks[source.id]
    assert len(chunks) == probe.chunk_count
    assert [chunk.content for chunk in chunks if chunk.flagged] == [marked]


async def test_web_results_of_a_job_are_screened_as_web_results() -> None:
    harness = build_harness()
    serve(harness)
    job_id = new_id()

    await run(harness, add_url(harness, job_id=job_id))

    [(screened_job, web, _)] = harness.screening.batches
    assert (screened_job, web) == (job_id, True)


async def test_a_source_whose_every_chunk_is_refused_fails() -> None:
    probe_harness = build_harness()
    serve(probe_harness)
    probe = await run(probe_harness, add_url(probe_harness))
    harness = build_harness()
    harness.screening.dropped_texts = frozenset(chunk.content for chunk in probe_harness.world.chunks[probe.id])
    serve(harness)

    source = await run(harness, add_url(harness))

    assert (source.status, source.error_code) == ("failed", "content_refused")


async def test_a_safety_outage_fails_the_ingest_without_storing_chunks() -> None:
    harness = build_harness()
    harness.screening.unavailable = True
    serve(harness)

    source = await run(harness, add_url(harness))

    assert (source.status, source.error_code) == ("failed", "safety_unavailable")
    assert harness.world.chunks.get(source.id) is None


async def test_held_chunks_are_excluded_from_retrieval_and_lookups() -> None:
    harness = build_harness()
    visible, held = new_id(), new_id()
    harness.search.eligible = [new_id()]
    harness.search.vector = [RankedChunk(held, False), RankedChunk(visible, False)]
    harness.search.found = {visible: passage(visible), held: passage(held)}
    harness.screening.held_ids = {held}
    async with harness.world.transaction() as session:
        result = await harness.service.retrieve(
            session,
            user_id=USER,
            source_ids=[new_id()],
            job_id=None,
            query_text="tides",
            query_embedding=EMBEDDING,
            token_budget=500,
            top_k=4,
        )
        looked_up = await harness.service.chunks_by_ids(session, user_id=USER, chunk_ids=[visible, held])

    assert [item.chunk_id for item in result] == [visible]
    assert set(looked_up) == {visible}


def test_the_parser_process_takes_its_limits_from_the_settings() -> None:
    settings = make_settings()

    process = parse_process_for(settings)

    assert process.memory_mib == settings.safety.parser_memory_mib
    assert process.cpu_seconds == settings.safety.parser_cpu_seconds
    assert process.wall_seconds == settings.safety.parser_wall_seconds
    assert process.require_limits is (sys.platform != "win32")
    assert set(process.environment) <= {"PATH", "SYSTEMROOT"}
