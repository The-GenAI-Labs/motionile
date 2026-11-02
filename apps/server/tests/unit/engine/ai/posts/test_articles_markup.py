import pytest

from motionile.engine.ai.articles import (
    VIDEO_PLACEHOLDER,
    VIDEO_PLACEHOLDER_HTML,
    has_video_placeholder,
    markdown_to_html,
    remove_video_placeholder,
    replace_video_placeholder,
    safe_markdown_keeping_fences,
    sanitize_html,
)


@pytest.mark.parametrize(
    ("dirty", "expected"),
    [
        ("<script>alert(1)</script><p>kept</p>", "<p>kept</p>"),
        ("<p>a</p><iframe src='https://evil.example'></iframe><p>b</p>", "<p>a</p><p>b</p>"),
        ('<p onclick="steal()">text</p>', "<p>text</p>"),
        ("<style>p{display:none}</style><p>x</p>", "<p>x</p>"),
        ("<object data='x'></object><embed src='x'><p>y</p>", "<p>y</p>"),
        ("<img src=x onerror=alert(1)><p>z</p>", "<p>z</p>"),
        ("<svg><script>1</script></svg><p>ok</p>", "<p>ok</p>"),
        ("<form action='x'><input name=a></form><p>f</p>", "<p>f</p>"),
        ("<video src=x></video><audio src=x></audio><p>m</p>", "<p>m</p>"),
        ("<!-- hidden --><p>c</p>", "<p>c</p>"),
        ("<marquee>moving</marquee>", "moving"),
        ("<h1>Top</h1><h5>Deep</h5>", "<h2>Top</h2><h4>Deep</h4>"),
        ("<p>1 &lt; 2 &amp; 3</p>", "<p>1 &lt; 2 &amp; 3</p>"),
    ],
)
def test_the_sanitizer_removes_everything_outside_the_allowlist(dirty: str, expected: str) -> None:
    assert sanitize_html(dirty) == expected


@pytest.mark.parametrize(
    "href",
    [
        "javascript:alert(1)",
        "JaVaScRiPt:alert(1)",
        " javascript:alert(1)",
        "java\tscript:alert(1)",
        "java\nscript:alert(1)",
        "data:text/html;base64,PHNjcmlwdD4=",
        "vbscript:msgbox(1)",
        "file:///etc/passwd",
        "//evil.example/x",
        "/relative/path",
        "https://",
        "",
    ],
)
def test_links_with_unsafe_targets_lose_the_link_and_keep_the_text(href: str) -> None:
    assert sanitize_html(f'<p><a href="{href}">click</a></p>') == "<p>click</p>"


def test_safe_links_keep_only_a_checked_href_and_a_fixed_rel() -> None:
    result = sanitize_html('<a href="https://example.org/a?b=1&c=2" target="_blank" onclick="x()" style="x">go</a>')

    assert result == '<a href="https://example.org/a?b=1&amp;c=2" rel="noopener noreferrer nofollow">go</a>'


def test_a_mailto_link_is_allowed() -> None:
    assert 'href="mailto:team@example.org"' in sanitize_html('<a href="mailto:team@example.org">mail</a>')


def test_code_keeps_only_a_language_class() -> None:
    assert sanitize_html('<pre><code class="language-python">x = 1</code></pre>') == (
        '<pre><code class="language-python">x = 1</code></pre>'
    )
    assert sanitize_html('<pre><code class="evil onclick">x</code></pre>') == "<pre><code>x</code></pre>"


def test_only_the_exact_video_placeholder_survives_as_a_div() -> None:
    assert sanitize_html(VIDEO_PLACEHOLDER_HTML) == VIDEO_PLACEHOLDER_HTML
    assert sanitize_html('<div data-motionile-video="placeholder" onclick="x()"></div>') == ""
    assert sanitize_html('<div data-motionile-video="other"></div>') == ""
    assert sanitize_html("<div>plain</div>") == "plain"
    assert sanitize_html('<div data-motionile-video="placeholder"><script>1</script></div>') == ""


def test_sanitizing_twice_changes_nothing() -> None:
    once = sanitize_html("<p>a &amp; b <b>x</b> <script>1</script><a href='https://example.org/?a=1&b=2'>l</a></p>")

    assert sanitize_html(once) == once


def test_markdown_renders_the_supported_blocks() -> None:
    markdown = "\n".join(
        [
            "## Heading",
            "",
            "A paragraph with **bold**, *italic*, _also italic_ and `code()`.",
            "",
            "- one",
            "- two",
            "",
            "1. first",
            "2. second",
            "",
            "> quoted",
            "",
            "---",
            "",
            "```python",
            "print('<hi>')",
            "```",
        ]
    )

    assert markdown_to_html(markdown) == (
        "<h2>Heading</h2>"
        "<p>A paragraph with <strong>bold</strong>, <em>italic</em>, <em>also italic</em> and "
        "<code>code()</code>.</p>"
        "<ul><li>one</li><li>two</li></ul>"
        "<ol><li>first</li><li>second</li></ol>"
        "<blockquote><p>quoted</p></blockquote>"
        "<hr>"
        "<pre><code class=\"language-python\">print('&lt;hi&gt;')</code></pre>"
    )


def test_markdown_never_lets_raw_html_through() -> None:
    html = markdown_to_html("Hello <script>alert(1)</script> world <img src=x onerror=alert(1)> <b>bold</b>")

    assert html == "<p>Hello alert(1) world bold</p>"


@pytest.mark.parametrize(
    "target", ["javascript:alert(1)", "data:text/html,x", "vbscript:x", "JAVASCRIPT:alert(1)", "file:///etc/passwd"]
)
def test_markdown_links_with_unsafe_schemes_become_plain_text(target: str) -> None:
    assert markdown_to_html(f"[click here]({target})") == "<p>click here</p>"


def test_markdown_links_with_safe_schemes_are_kept() -> None:
    assert markdown_to_html("[the guide](https://example.org/guide)") == (
        '<p><a href="https://example.org/guide" rel="noopener noreferrer nofollow">the guide</a></p>'
    )


def test_markdown_images_are_removed() -> None:
    assert markdown_to_html("Look ![tracker](https://evil.example/pixel.png) here") == "<p>Look here</p>"


def test_text_inside_a_fence_is_never_interpreted() -> None:
    html = markdown_to_html("```js\nconst a = '<script>x</script>';\n[x](javascript:alert(1))\n```")

    assert "<script>" not in html
    assert "&lt;script&gt;x&lt;/script&gt;" in html
    assert "[x](javascript:alert(1))" in html


def test_the_placeholder_line_becomes_one_marked_div_and_a_second_one_is_dropped() -> None:
    html = markdown_to_html(f"Intro\n\n{VIDEO_PLACEHOLDER}\n\nMiddle\n\n{VIDEO_PLACEHOLDER}\n")

    assert html == f"<p>Intro</p>{VIDEO_PLACEHOLDER_HTML}<p>Middle</p>"


def test_a_code_span_inside_a_link_label_is_restored() -> None:
    assert markdown_to_html("[`code` here](https://example.org)") == (
        '<p><a href="https://example.org" rel="noopener noreferrer nofollow"><code>code</code> here</a></p>'
    )


def test_a_nul_character_cannot_forge_a_placeholder_slot() -> None:
    html = markdown_to_html("a `code` b \x000\x00 c")

    assert "\x00" not in html
    assert html.count("<code>") == 1


def test_safe_markdown_reports_whether_it_changed_anything() -> None:
    assert safe_markdown_keeping_fences("plain **text**") == ("plain **text**", False)
    cleaned, changed = safe_markdown_keeping_fences("a <i>b</i> ![x](https://e.org/p.png)")
    assert changed
    assert cleaned == "a b "


def test_fenced_code_is_left_untouched_by_the_cleaner() -> None:
    text = "```html\n<div>kept</div>\n```"

    assert safe_markdown_keeping_fences(text) == (text, False)


def test_placeholder_helpers_find_replace_and_remove_the_marker() -> None:
    markdown = f"Intro\n\n{VIDEO_PLACEHOLDER}\n\nBody"
    html = f"<p>Intro</p>{VIDEO_PLACEHOLDER_HTML}<p>Body</p>"

    assert has_video_placeholder(markdown)
    assert has_video_placeholder(html)
    assert not has_video_placeholder("Intro")
    assert replace_video_placeholder(markdown, "{% embed https://video.example/v %}") == (
        "Intro\n\n{% embed https://video.example/v %}\n\nBody"
    )
    assert replace_video_placeholder(html, "<iframe></iframe>") == "<p>Intro</p><iframe></iframe><p>Body</p>"
    assert remove_video_placeholder(html) == "<p>Intro</p><p>Body</p>"
