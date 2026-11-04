from uuid import uuid4

import pytest
from pydantic import ValidationError

from motionile.engine.ai.articles import VIDEO_PLACEHOLDER_HTML
from motionile.modules.publishing.publication_schemas import MAX_ARTICLE_BYTES, TargetInput

pytestmark = pytest.mark.unit


def target(article: dict[str, object] | None) -> TargetInput:
    return TargetInput.model_validate({"accountId": str(uuid4()), "article": article})


def test_user_supplied_article_html_is_sanitized_at_the_boundary() -> None:
    dirty = (
        '<p onclick="steal()">Hello</p><script>alert(1)</script><iframe src="https://evil.example"></iframe>'
        '<a href="javascript:alert(1)">x</a><img src=x onerror=alert(1)><style>p{}</style>'
    )

    cleaned = target({"html": dirty, "markdown": "kept **as is**", "title": "T"}).article

    assert cleaned is not None
    assert cleaned["html"] == "<p>Hello</p>x"
    assert cleaned["markdown"] == "kept **as is**"
    assert cleaned["title"] == "T"


def test_links_keep_a_safe_href_and_gain_a_hardened_rel() -> None:
    cleaned = target({"html": '<p><a href="https://example.org/a" target="_blank">go</a></p>'}).article

    assert cleaned is not None
    assert cleaned["html"] == '<p><a href="https://example.org/a" rel="noopener noreferrer nofollow">go</a></p>'


def test_the_video_placeholder_survives_sanitizing() -> None:
    cleaned = target({"html": f"<p>Intro</p>{VIDEO_PLACEHOLDER_HTML}<p>Body</p>"}).article

    assert cleaned is not None
    assert cleaned["html"] == f"<p>Intro</p>{VIDEO_PLACEHOLDER_HTML}<p>Body</p>"


def test_an_article_without_html_or_with_a_non_string_value_is_left_alone() -> None:
    assert target(None).article is None
    assert target({"markdown": "text"}).article == {"markdown": "text"}
    assert target({"html": 5}).article == {"html": 5}


def test_an_oversized_article_is_refused_before_and_after_sanitizing() -> None:
    with pytest.raises(ValidationError):
        target({"html": "<p>" + "a" * MAX_ARTICLE_BYTES + "</p>"})
