import pytest
from pydantic import ValidationError

from motionile.modules.knowledge.exceptions import UrlNotAllowedError
from motionile.modules.knowledge.schemas import AddUrlRequest, PreviewQuery, SourceListQuery, UploadFields
from motionile.modules.knowledge.upload import filename_title
from motionile.modules.knowledge.urls import normalize_url


def test_urls_are_normalized_without_their_fragment() -> None:
    assert normalize_url(" HTTPS://Example.COM/a/b?x=1#section ", allow_http=False) == "https://example.com/a/b?x=1"


@pytest.mark.parametrize(
    "raw",
    [
        "ftp://example.com/file",
        "http://example.com/page",
        "https://user:secret@example.com/",
        "https://",
        "not a url",
        "https://exa mple.com/",
        "javascript:alert(1)",
        "https://example.com/" + "a" * 2100,
    ],
)
def test_unsafe_or_malformed_addresses_are_rejected(raw: str) -> None:
    with pytest.raises(UrlNotAllowedError):
        normalize_url(raw, allow_http=False)


def test_plain_http_is_accepted_only_when_the_test_switch_allows_it() -> None:
    assert normalize_url("http://127.0.0.1:8080/page", allow_http=True) == "http://127.0.0.1:8080/page"


def test_the_add_request_is_closed_stripped_and_bounded() -> None:
    assert AddUrlRequest.model_validate({"url": "  https://example.com/x  "}).url == "https://example.com/x"
    for body in ({"url": ""}, {"url": "short"}, {"url": "https://example.com/", "extra": 1}, {"url": "h" * 2049}):
        with pytest.raises(ValidationError):
            AddUrlRequest.model_validate(body)


def test_listing_filters_exclude_web_sources_and_unknown_values() -> None:
    assert SourceListQuery.model_validate({"kind": "document", "status": "ready", "limit": 5}).kind == "document"
    for body in ({"kind": "web"}, {"status": "processing"}, {"limit": 0}, {"unknown": 1}):
        with pytest.raises(ValidationError):
            SourceListQuery.model_validate(body)


def test_preview_pages_are_bounded() -> None:
    assert PreviewQuery.model_validate({}).limit == 5
    for body in ({"offset": -1}, {"limit": 0}, {"limit": 21}, {"offset": 100_001}):
        with pytest.raises(ValidationError):
            PreviewQuery.model_validate(body)


def test_upload_titles_are_bounded() -> None:
    assert UploadFields.model_validate({"title": " Notes "}).title == "Notes"
    with pytest.raises(ValidationError):
        UploadFields.model_validate({"title": "t" * 201})
    with pytest.raises(ValidationError):
        UploadFields.model_validate({"unknown": "x"})


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("Tides report.pdf", "Tides report"),
        ("C:\\Users\\me\\notes.final.md", "notes.final"),
        ("../../etc/passwd", "passwd"),
        ("", None),
        (None, None),
    ],
)
def test_default_titles_come_from_a_sanitized_filename(filename: str | None, expected: str | None) -> None:
    assert filename_title(filename) == expected
