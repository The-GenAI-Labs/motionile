from dataclasses import replace
from datetime import timedelta

import pytest
from tests.unit.engine.ai.rag.documents import LONG_PARAGRAPH, build_pdf, html_page
from tests.unit.modules.knowledge.support import OTHER, USER, Harness, build_harness, unique_url

from motionile.core.ids import new_id
from motionile.core.pagination import Cursor
from motionile.modules.knowledge.exceptions import (
    SourceBusyError,
    SourceExistsError,
    SourceLimitReachedError,
    SourceNotFoundError,
    SourceNotReadyError,
    SourceNotRefreshableError,
    UploadTooLargeError,
    UploadUnsupportedError,
    UrlNotAllowedError,
)
from motionile.modules.knowledge.repository import SourceFilter
from motionile.modules.knowledge.service import WebPage
from motionile.modules.knowledge.upload import DocumentUpload
from motionile.modules.media import user_knowledge_prefix

ALL = SourceFilter()
ARTICLE = f"<main><h1>Tides</h1><p>{LONG_PARAGRAPH}</p></main>"


def serve_page(harness: Harness, url: str, body: bytes | None = None) -> None:
    host = url.split("/")[2]
    harness.http.respond(f"https://{host}/robots.txt", b"", content_type="text/plain")
    harness.http.respond(url, body or html_page(ARTICLE, title=f"Page {url[-6:]}"))


async def test_adding_a_url_creates_a_pending_source_and_queues_ingestion() -> None:
    harness = build_harness()

    view = await harness.service.add_url(USER, "https://Example.com/tides#top")

    assert view.uri == "https://example.com/tides"
    assert (view.kind, view.status.value, view.chunk_count) == ("url", "pending", 0)
    assert harness.enqueued == [view.id]
    assert harness.world.sources[view.id].user_id == USER


async def test_the_same_address_cannot_be_added_twice_by_one_user_but_can_by_another() -> None:
    harness = build_harness()
    await harness.service.add_url(USER, "https://example.com/tides")

    with pytest.raises(SourceExistsError):
        await harness.service.add_url(USER, "https://example.com/tides#again")

    assert (await harness.service.add_url(OTHER, "https://example.com/tides")).uri == "https://example.com/tides"


async def test_unsafe_addresses_are_rejected_before_anything_is_stored() -> None:
    harness = build_harness()

    for url in ("http://example.com/", "ftp://example.com/x", "https://user:pw@example.com/"):
        with pytest.raises(UrlNotAllowedError):
            await harness.service.add_url(USER, url)

    assert harness.world.sources == {}
    assert harness.enqueued == []


async def test_the_source_limit_is_enforced_per_user() -> None:
    harness = build_harness()
    harness.runtime.limits_value = replace(harness.runtime.limits_value, max_sources_per_user=2)
    await harness.service.add_url(USER, unique_url())
    await harness.service.add_url(USER, unique_url())

    with pytest.raises(SourceLimitReachedError):
        await harness.service.add_url(USER, unique_url())

    await harness.service.add_url(OTHER, unique_url())


async def test_web_sources_do_not_count_toward_the_source_limit() -> None:
    harness = build_harness()
    harness.runtime.limits_value = replace(harness.runtime.limits_value, max_sources_per_user=1)
    harness.world.add_source(USER, kind="web", job_id=new_id(), expires_at=harness.clock.now())

    await harness.service.add_url(USER, unique_url())


async def test_an_uploaded_document_is_stored_privately_and_queued() -> None:
    harness = build_harness()
    upload = DocumentUpload(LONG_PARAGRAPH.encode(), "Tide notes")

    view = await harness.service.add_document(USER, upload)

    source = harness.world.sources[view.id]
    asset = harness.world.media.assets[source.asset_id]  # type: ignore[index]
    assert (view.kind, view.title, view.content_type, view.byte_size) == (
        "document",
        "Tide notes",
        "text/plain",
        len(upload.content),
    )
    assert asset.kind == "knowledge_document"
    assert asset.owner_user_id == USER
    assert asset.storage_key == f"{user_knowledge_prefix(USER)}{view.id}/document.txt"
    assert asset.storage_key in harness.storage.objects
    assert harness.enqueued == [view.id]
    assert "storage" not in view.model_dump_json().lower()


async def test_uploads_are_classified_by_content_and_never_by_name() -> None:
    harness = build_harness()
    pdf = build_pdf([["Tides follow the moon."]])

    view = await harness.service.add_document(USER, DocumentUpload(pdf, None))

    assert view.content_type == "application/pdf"
    assert view.title == "Document"
    assert next(iter(harness.storage.objects)).endswith("document.pdf")


@pytest.mark.parametrize(
    "content",
    [b"", b"   \n", b"\x00\x01\x02" * 100, html_page("<p>" + LONG_PARAGRAPH + "</p>"), b"#!/bin/sh\necho hi\n"],
)
async def test_unsupported_or_empty_uploads_are_rejected_and_leave_nothing_behind(content: bytes) -> None:
    harness = build_harness()

    with pytest.raises(UploadUnsupportedError):
        await harness.service.add_document(USER, DocumentUpload(content, "x"))

    assert harness.world.sources == {}
    assert harness.storage.objects == {}


async def test_uploads_over_the_size_limit_are_rejected() -> None:
    harness = build_harness()
    harness.runtime.limits_value = replace(harness.runtime.limits_value, max_upload_bytes=10)

    with pytest.raises(UploadTooLargeError):
        await harness.service.add_document(USER, DocumentUpload(LONG_PARAGRAPH.encode(), None))

    assert harness.storage.objects == {}
    assert await harness.service.upload_limit() == 10


async def test_a_failed_quota_check_stores_no_file() -> None:
    harness = build_harness()
    harness.runtime.limits_value = replace(harness.runtime.limits_value, max_sources_per_user=0)

    with pytest.raises(SourceLimitReachedError):
        await harness.service.add_document(USER, DocumentUpload(LONG_PARAGRAPH.encode(), None))

    assert harness.storage.objects == {}


async def test_listing_shows_only_the_callers_library_never_web_sources() -> None:
    harness = build_harness()
    mine = [harness.world.add_source(USER, title=f"Mine {index}") for index in range(3)]
    harness.world.add_source(OTHER, title="Theirs")
    harness.world.add_source(USER, kind="web", job_id=new_id(), expires_at=harness.clock.now(), title="Web")

    listing = await harness.service.list_sources(USER, ALL, None, 10)

    assert [item.id for item in listing.items] == [source.id for source in reversed(mine)]
    assert listing.next_cursor is None


async def test_listing_pages_with_a_cursor_and_filters_by_kind_and_status() -> None:
    harness = build_harness()
    for index in range(5):
        harness.world.add_source(
            USER,
            kind="document" if index % 2 else "url",
            status="failed" if index == 4 else "ready",
            uri=None if index % 2 else unique_url(),
            asset_id=new_id() if index % 2 else None,
        )

    first = await harness.service.list_sources(USER, ALL, None, 2)
    assert len(first.items) == 2
    assert isinstance(first.next_cursor, Cursor)
    second = await harness.service.list_sources(USER, ALL, first.next_cursor, 2)
    third = await harness.service.list_sources(USER, ALL, second.next_cursor, 2)
    assert len({item.id for page in (first, second, third) for item in page.items}) == 5
    assert third.next_cursor is None

    documents = await harness.service.list_sources(USER, SourceFilter(kind="document"), None, 10)
    failed = await harness.service.list_sources(USER, SourceFilter(status="failed"), None, 10)
    assert {item.kind for item in documents.items} == {"document"}
    assert [item.status.value for item in failed.items] == ["failed"]


async def test_another_users_source_and_web_sources_are_not_found() -> None:
    harness = build_harness()
    theirs = harness.world.add_source(OTHER)
    web = harness.world.add_source(USER, kind="web", job_id=new_id(), expires_at=harness.clock.now())

    for source_id in (theirs.id, web.id, new_id()):
        with pytest.raises(SourceNotFoundError):
            await harness.service.get_source(USER, source_id)
        with pytest.raises(SourceNotFoundError):
            await harness.service.preview(USER, source_id, 0, 5)
        with pytest.raises(SourceNotFoundError):
            await harness.service.refresh(USER, source_id)
        with pytest.raises(SourceNotFoundError):
            await harness.service.delete_source(USER, source_id)

    assert theirs.id in harness.world.sources
    assert web.id in harness.world.sources


async def test_preview_pages_through_the_chunks_of_a_ready_source() -> None:
    harness = build_harness()
    url = unique_url()
    serve_page(harness, url, html_page("".join(f"<h2>Part {n}</h2><p>{LONG_PARAGRAPH}</p>" for n in range(14))))
    view = await harness.service.add_url(USER, url)
    await harness.runner.run(view.id)

    first = await harness.service.preview(USER, view.id, 0, 2)
    assert first.total_chunks > 2
    assert [item.position for item in first.items] == [0, 1]
    assert first.next_offset == 2
    last = await harness.service.preview(USER, view.id, first.total_chunks - 1, 5)
    assert [item.position for item in last.items] == [first.total_chunks - 1]
    assert last.next_offset is None
    assert first.items[0].text


async def test_preview_requires_a_ready_source() -> None:
    harness = build_harness()
    view = await harness.service.add_url(USER, unique_url())

    with pytest.raises(SourceNotReadyError):
        await harness.service.preview(USER, view.id, 0, 5)


async def test_refresh_requeues_a_ready_or_failed_url_source() -> None:
    harness = build_harness()
    for status in ("ready", "failed"):
        source = harness.world.add_source(
            USER, status=status, error_code="fetch_failed" if status == "failed" else None
        )

        view = await harness.service.refresh(USER, source.id)

        assert view.status.value == "pending"
        assert view.error_code is None
        assert harness.enqueued[-1] == source.id


async def test_refresh_is_rejected_for_documents_and_busy_sources() -> None:
    harness = build_harness()
    document = harness.world.add_source(USER, kind="document", uri=None, asset_id=new_id())
    busy = harness.world.add_source(USER, status="ingesting")

    with pytest.raises(SourceNotRefreshableError):
        await harness.service.refresh(USER, document.id)
    with pytest.raises(SourceBusyError):
        await harness.service.refresh(USER, busy.id)

    assert harness.enqueued == []


async def test_deleting_a_document_removes_chunks_row_asset_and_stored_file() -> None:
    harness = build_harness()
    view = await harness.service.add_document(USER, DocumentUpload(LONG_PARAGRAPH.encode(), None))
    await harness.runner.run(view.id)
    assert harness.world.chunks[view.id]

    await harness.service.delete_source(USER, view.id)

    assert harness.world.sources == {}
    assert view.id not in harness.world.chunks
    assert harness.world.media.assets == {}
    assert harness.storage.objects == {}


async def test_ingesting_a_url_end_to_end_through_the_service() -> None:
    harness = build_harness()
    url = unique_url()
    serve_page(harness, url)
    view = await harness.service.add_url(USER, url)

    await harness.runner.run(view.id)

    ready = await harness.service.get_source(USER, view.id)
    assert ready.status.value == "ready"
    assert ready.chunk_count >= 1


async def test_web_sources_are_job_scoped_expiring_and_returned_as_references() -> None:
    harness = build_harness()
    job_id = new_id()
    urls = [unique_url(f"site{index}.example.org") for index in range(3)]
    for url in urls:
        serve_page(harness, url)

    result = await harness.service.add_web_sources(
        user_id=USER, job_id=job_id, pages=[WebPage(url, f"Title {index}") for index, url in enumerate(urls)]
    )

    assert [ref.uri for ref in result.sources] == urls
    assert [ref.title for ref in result.sources] == ["Title 0", "Title 1", "Title 2"]
    assert (result.skipped, result.failed) == (0, 0)
    for ref in result.sources:
        source = harness.world.sources[ref.source_id]
        assert (source.kind, source.job_id, source.status, source.user_id) == ("web", job_id, "ready", USER)
        assert source.expires_at == harness.clock.now() + timedelta(days=30)
    assert all(source.job_id is not None for source in harness.world.sources.values())
    assert await harness.service.list_sources(USER, ALL, None, 10) is not None
    assert (await harness.service.list_sources(USER, ALL, None, 10)).items == []


async def test_web_sources_apply_the_blocklist_and_allowlist_again_and_cap_the_count() -> None:
    harness = build_harness()
    harness.runtime.max_results = 2
    good = [unique_url("good.example.org"), unique_url("good.example.org")]
    blocked = unique_url("tracker.example.net")
    outside = unique_url("elsewhere.example.com")
    for url in (*good, blocked, outside):
        serve_page(harness, url)

    result = await harness.service.add_web_sources(
        user_id=USER,
        job_id=new_id(),
        pages=[
            WebPage(blocked),
            WebPage(outside),
            *[WebPage(url) for url in good],
            WebPage(unique_url("good.example.org")),
        ],
        blocklist=["tracker.example.net"],
        allowlist=["good.example.org"],
    )

    assert [ref.uri for ref in result.sources] == good
    assert result.skipped == 2
    assert blocked not in harness.http.urls()
    assert outside not in harness.http.urls()


async def test_a_page_that_redirects_into_a_blocked_domain_is_dropped_after_the_fetch() -> None:
    harness = build_harness()
    start = unique_url("good.example.org")
    landing = unique_url("tracker.example.net")
    harness.http.respond("https://good.example.org/robots.txt", b"")
    harness.http.respond("https://tracker.example.net/robots.txt", b"")
    harness.http.respond(start, html_page(ARTICLE), final_url=landing)
    job_id = new_id()

    result = await harness.service.add_web_sources(
        user_id=USER, job_id=job_id, pages=[WebPage(start)], blocklist=["tracker.example.net"]
    )

    assert result.sources == []
    assert result.failed == 1
    assert harness.world.sources == {}
    assert "https://tracker.example.net/robots.txt" not in harness.http.urls()


async def test_a_page_that_redirects_outside_the_allowlist_is_dropped() -> None:
    harness = build_harness()
    start = unique_url("good.example.org")
    harness.http.respond("https://good.example.org/robots.txt", b"")
    harness.http.respond(start, html_page(ARTICLE), final_url=unique_url("elsewhere.example.com"))

    result = await harness.service.add_web_sources(
        user_id=USER, job_id=new_id(), pages=[WebPage(start)], allowlist=["good.example.org"]
    )

    assert (len(result.sources), result.failed) == (0, 1)


async def test_a_failing_page_is_dropped_while_the_others_are_kept() -> None:
    harness = build_harness()
    good, missing, walled = unique_url("a.example.org"), unique_url("b.example.org"), unique_url("c.example.org")
    serve_page(harness, good)
    harness.http.respond("https://b.example.org/robots.txt", b"")
    harness.http.respond(walled, html_page("<form><input type='password'><button>Sign in</button></form>"))
    harness.http.respond("https://c.example.org/robots.txt", b"")
    job_id = new_id()

    result = await harness.service.add_web_sources(
        user_id=USER, job_id=job_id, pages=[WebPage(good), WebPage(missing), WebPage(walled)]
    )

    assert [ref.uri for ref in result.sources] == [good]
    assert result.failed == 2
    assert {source.uri for source in harness.world.sources.values()} == {good}


async def test_web_pages_that_are_unsafe_urls_are_skipped_not_fetched() -> None:
    harness = build_harness()

    result = await harness.service.add_web_sources(
        user_id=USER,
        job_id=new_id(),
        pages=[WebPage("http://example.com/plain"), WebPage("https://user:pw@example.com/"), WebPage("https://")],
    )

    assert result.sources == []
    assert result.skipped == 3
    assert harness.http.calls == []


async def test_repeating_the_web_step_for_a_job_reuses_the_ready_sources() -> None:
    harness = build_harness()
    job_id = new_id()
    url = unique_url("repeat.example.org")
    serve_page(harness, url)

    first = await harness.service.add_web_sources(user_id=USER, job_id=job_id, pages=[WebPage(url)])
    fetches = len(harness.http.calls)
    second = await harness.service.add_web_sources(user_id=USER, job_id=job_id, pages=[WebPage(url)])

    assert [ref.source_id for ref in second.sources] == [ref.source_id for ref in first.sources]
    assert len(harness.http.calls) == fetches
    assert len(harness.world.sources) == 1


async def test_expired_web_sources_and_their_chunks_are_purged_but_library_sources_stay() -> None:
    harness = build_harness()
    job_id = new_id()
    url = unique_url("expiring.example.org")
    serve_page(harness, url)
    result = await harness.service.add_web_sources(user_id=USER, job_id=job_id, pages=[WebPage(url)])
    library = await harness.service.add_document(USER, DocumentUpload(LONG_PARAGRAPH.encode(), None))
    await harness.runner.run(library.id)
    assert harness.world.chunks[result.sources[0].source_id]

    assert await harness.service.purge_expired_web_sources() == 0
    harness.clock.advance(timedelta(days=31))
    assert await harness.service.purge_expired_web_sources() == 1

    assert set(harness.world.sources) == {library.id}
    assert set(harness.world.chunks) == {library.id}


async def test_stalled_sources_are_failed_with_a_clear_message() -> None:
    harness = build_harness()
    stuck = harness.world.add_source(USER, status="ingesting")
    fresh = harness.world.add_source(USER, status="ingesting")
    harness.clock.advance(timedelta(hours=2))
    fresh.updated_at = harness.clock.now()

    assert await harness.service.fail_stalled() == 1

    assert (stuck.status, stuck.error_code) == ("failed", "processing_stalled")
    assert fresh.status == "ingesting"
