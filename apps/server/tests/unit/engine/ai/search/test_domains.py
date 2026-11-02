import pytest

from motionile.engine.ai.search import (
    SearchResult,
    domain_matches,
    filter_results,
    host_of,
    is_url_allowed,
    normalize_domain,
    normalize_domains,
)


def result(url: str) -> SearchResult:
    return SearchResult(title=url, url=url, snippet="")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Example.COM", "example.com"),
        ("*.example.com", "example.com"),
        (".example.com.", "example.com"),
        ("  news.bbc.co.uk ", "news.bbc.co.uk"),
        ("b\u00fccher.example", "xn--bcher-kva.example"),
        ("", None),
        ("   ", None),
        ("https://example.com", None),
        ("example.com/path", None),
        ("example.com:8080", None),
        ("exa mple.com", None),
        ("-bad-.com", None),
    ],
)
def test_domains_are_normalized(raw: str, expected: str | None) -> None:
    assert normalize_domain(raw) == expected


def test_normalize_domains_drops_invalid_entries() -> None:
    assert normalize_domains(["A.com", "bad/entry", "", "b.org"]) == frozenset({"a.com", "b.org"})


@pytest.mark.parametrize(
    ("host", "domain", "expected"),
    [
        ("example.com", "example.com", True),
        ("www.example.com", "example.com", True),
        ("a.b.example.com", "example.com", True),
        ("notexample.com", "example.com", False),
        ("example.com.evil.io", "example.com", False),
        ("example.org", "example.com", False),
        ("com", "example.com", False),
    ],
)
def test_domain_matching_includes_subdomains_only(host: str, domain: str, expected: bool) -> None:
    assert domain_matches(host, domain) is expected


@pytest.mark.parametrize(
    ("url", "host"),
    [
        ("https://Example.COM/path?q=1", "example.com"),
        ("http://example.com:8080/", "example.com"),
        ("https://example.com./", "example.com"),
        ("https://sub.example.com", "sub.example.com"),
        ("https://[2001:db8::1]/", "2001:db8::1"),
        ("https://b\u00fccher.example/", "xn--bcher-kva.example"),
        ("ftp://example.com/", None),
        ("javascript:alert(1)", None),
        ("https://user:pass@example.com/", None),
        ("https://example.com\\@evil.io/", None),
        ("https://exa mple.com/", None),
        ("https://example.com/\n", None),
        ("not a url", None),
        ("", None),
    ],
)
def test_host_extraction_matches_what_the_fetcher_will_connect_to(url: str, host: str | None) -> None:
    assert host_of(url) == host


def test_the_blocklist_wins_over_the_allowlist() -> None:
    assert not is_url_allowed("https://www.example.com/a", ["example.com"], ["example.com"])


def test_an_empty_allowlist_allows_everything_not_blocked() -> None:
    assert is_url_allowed("https://anything.org/a", [], [])
    assert not is_url_allowed("https://spam.io/a", ["spam.io"], [])


def test_a_non_empty_allowlist_is_exclusive() -> None:
    assert is_url_allowed("https://docs.python.org/3/", [], ["python.org"])
    assert not is_url_allowed("https://python.org.evil.io/", [], ["python.org"])
    assert not is_url_allowed("https://evil.io/?u=python.org", [], ["python.org"])
    assert not is_url_allowed("https://evil.io/python.org", [], ["python.org"])


@pytest.mark.parametrize(
    "url",
    [
        "https://allowed.com@evil.io/",
        "https://evil.io\\@allowed.com/",
        "https://allowed.com%2f@evil.io/",
        "https://evil.io#@allowed.com/",
    ],
)
def test_url_tricks_cannot_pass_the_allowlist(url: str) -> None:
    assert not is_url_allowed(url, [], ["allowed.com"])


def test_unparseable_urls_are_never_allowed() -> None:
    assert not is_url_allowed("not a url", [], [])
    assert not is_url_allowed("https:///path", [], [])


def test_results_are_filtered_with_subdomain_matching() -> None:
    results = [
        result("https://www.good.org/a"),
        result("https://ads.spam.io/b"),
        result("https://good.org.evil.io/c"),
        result("https://other.net/d"),
    ]

    assert [item.url for item in filter_results(results, ["spam.io"], [])] == [
        "https://www.good.org/a",
        "https://good.org.evil.io/c",
        "https://other.net/d",
    ]
    assert [item.url for item in filter_results(results, ["spam.io"], ["good.org"])] == ["https://www.good.org/a"]


def test_filtering_preserves_order_and_drops_unparseable_urls() -> None:
    results = [result("ftp://x.org/a"), result("https://b.org/"), result("https://a.org/")]

    assert [item.url for item in filter_results(results, [], [])] == ["https://b.org/", "https://a.org/"]
