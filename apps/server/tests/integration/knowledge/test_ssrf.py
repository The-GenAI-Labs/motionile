import pytest
from tests.integration.knowledge.fixture_server import FixtureSite
from tests.integration.knowledge.support import BASE, KnowledgeApi
from tests.integration.test_auth import csrf
from tests.unit.engine.ai.rag.documents import LONG_PARAGRAPH, html_page

ARTICLE = html_page(f"<main><h1>Tides</h1><p>{LONG_PARAGRAPH}</p></main>", title="Tides")
PRIVATE_TARGETS = [
    "http://169.254.169.254/latest/meta-data/",
    "http://10.0.0.5/admin",
    "http://192.168.0.1/",
    "http://172.16.0.9/",
    "http://[fd00::1]/",
    "http://[fe80::1]/",
    "http://0.0.0.0/",
]
REDIRECT_TARGETS = [*PRIVATE_TARGETS, "http://2130706433/", "http://0x7f000001/", "file:///etc/passwd"]


@pytest.mark.parametrize("target", PRIVATE_TARGETS)
async def test_urls_pointing_at_private_or_metadata_addresses_fail_as_blocked(
    knowledge_api: KnowledgeApi, target: str
) -> None:
    source = await knowledge_api.ingest_url(target)

    assert source["status"] == "failed"
    assert source["errorCode"] == "url_blocked"
    assert source["error"] == "This address cannot be fetched."
    assert await knowledge_api.scalar("SELECT count(*) FROM rag_chunks") == 0


@pytest.mark.parametrize("target", REDIRECT_TARGETS)
async def test_a_redirect_from_the_fixture_server_to_a_private_address_is_blocked(
    knowledge_api: KnowledgeApi, fixture_site: FixtureSite, target: str
) -> None:
    url = fixture_site.redirect("/bounce", target)

    source = await knowledge_api.ingest_url(url)

    assert (source["status"], source["errorCode"]) == ("failed", "url_blocked")
    assert fixture_site.paths().count("/bounce") == 1


async def test_a_redirect_chain_that_ends_on_the_metadata_service_is_blocked(
    knowledge_api: KnowledgeApi, fixture_site: FixtureSite
) -> None:
    fixture_site.redirect("/hop-2", "http://169.254.169.254/latest/api/token")
    url = fixture_site.redirect("/hop-1", fixture_site.origin + "/hop-2")

    source = await knowledge_api.ingest_url(url)

    assert (source["status"], source["errorCode"]) == ("failed", "url_blocked")
    assert "/hop-2" in fixture_site.paths()


async def test_a_redirect_loop_fails_without_hanging(knowledge_api: KnowledgeApi, fixture_site: FixtureSite) -> None:
    fixture_site.redirect("/loop-b", fixture_site.origin + "/loop-a")
    url = fixture_site.redirect("/loop-a", fixture_site.origin + "/loop-b")

    source = await knowledge_api.ingest_url(url)

    assert source["status"] == "failed"
    assert source["errorCode"] == "url_blocked"


async def test_a_redirect_to_another_page_on_the_fixture_server_is_followed(
    knowledge_api: KnowledgeApi, fixture_site: FixtureSite
) -> None:
    fixture_site.serve("/final", ARTICLE)
    url = fixture_site.redirect("/moved", fixture_site.origin + "/final", status=301)

    source = await knowledge_api.ingest_url(url)

    assert source["status"] == "ready"


async def test_without_the_fixture_switch_plain_http_is_refused_and_loopback_is_blocked(
    knowledge_api: KnowledgeApi, fixture_site: FixtureSite
) -> None:
    knowledge_api.rebind(allow_private_fetch=False)

    plain_http = await knowledge_api.add_url(fixture_site.serve("/plain", ARTICLE))
    loopback = await knowledge_api.ingest_url("https://127.0.0.1/page")

    assert plain_http.status_code == 422
    assert plain_http.json()["code"] == "knowledge_url_not_allowed"
    assert (loopback["status"], loopback["errorCode"]) == ("failed", "url_blocked")
    assert fixture_site.paths() == []


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.com/file",
        "file:///etc/passwd",
        "gopher://example.com/",
        "https://user:secret@example.com/page",
        "javascript:alert(1)",
        "https://",
        "not a url",
    ],
)
async def test_malformed_or_non_web_addresses_are_rejected_at_the_api(knowledge_api: KnowledgeApi, url: str) -> None:
    response = await knowledge_api.add_url(url)

    assert response.status_code == 422
    assert await knowledge_api.scalar("SELECT count(*) FROM rag_sources") == 0


async def test_the_add_body_is_closed_and_needs_a_session(knowledge_api: KnowledgeApi) -> None:
    client = knowledge_api.primary

    extra = await client.post(f"{BASE}/urls", json={"url": "https://example.com/a", "extra": 1}, headers=csrf(client))
    anonymous = await knowledge_api.media.anonymous.post(f"{BASE}/urls", json={"url": "https://example.com/a"})

    assert extra.status_code == 422
    assert anonymous.status_code in {401, 403}


@pytest.mark.parametrize(
    "target", ["http://127.0.0.1:9/page", "http://127.0.0.1:8766/page", "http://localhost:8765/page"]
)
async def test_the_test_switch_reaches_only_the_single_fixture_origin(
    knowledge_api: KnowledgeApi, fixture_site: FixtureSite, target: str
) -> None:
    del fixture_site

    source = await knowledge_api.ingest_url(target)

    assert (source["status"], source["errorCode"]) == ("failed", "url_blocked")
