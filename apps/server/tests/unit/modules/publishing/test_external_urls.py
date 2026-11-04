import pytest

from motionile.modules.publishing.providers.external_urls import MAX_EXTERNAL_URL_CHARS, safe_external_url

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/post",
        "https://blog.example.com:443/p?x=1#top",
        "https://cdn.example.org/a.png",
        "https://xn--bcher-kva.example/p",
    ],
)
def test_public_https_urls_pass_unchanged(url: str) -> None:
    assert safe_external_url(url) == url


@pytest.mark.parametrize(
    "url",
    [
        None,
        "",
        "javascript:alert(1)",
        "data:text/html,<script>1</script>",
        "http://example.com/post",
        "//example.com/post",
        "/relative/path",
        "https://user:pass@example.com/p",
        "https://user@example.com/p",
        "https://example.com:8443/p",
        "https://example.com:notaport/p",
        "https://localhost/p",
        "https://127.0.0.1/p",
        "https://[::1]/p",
        "https://exa mple.com/p",
        "https://example.com/p\n",
        "https://example.com/\x00",
        "https://example.com/\u200bp",
        "https://example.com/" + "a" * MAX_EXTERNAL_URL_CHARS,
        "https://",
    ],
)
def test_unsafe_urls_are_dropped(url: str | None) -> None:
    assert safe_external_url(url) is None


def test_the_length_limit_is_inclusive() -> None:
    url = "https://example.com/" + "a" * (MAX_EXTERNAL_URL_CHARS - len("https://example.com/"))

    assert safe_external_url(url) == url


def test_a_site_host_restricts_the_url_to_that_host_ignoring_case() -> None:
    assert safe_external_url("https://Blog.Example.com/p", "blog.example.com") == "https://Blog.Example.com/p"
    assert safe_external_url("https://evil.example/p", "blog.example.com") is None
    assert safe_external_url("https://blog.example.com.evil.example/p", "blog.example.com") is None


def test_other_hosts_extend_the_allowed_set() -> None:
    assert safe_external_url("https://www.example.com/p", "blog.example.com", "www.example.com") is not None
    assert safe_external_url("https://evil.example/p", "blog.example.com", "www.example.com") is None
