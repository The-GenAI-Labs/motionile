import gzip

import pytest

from motionile.engine.brand.svg_sanitize import (
    MAX_DEPTH,
    MAX_SVG_BYTES,
    SanitizedSvg,
    SvgUnsafeError,
    sanitize_svg,
)

NS = 'xmlns="http://www.w3.org/2000/svg"'
LOGO = (
    f'<svg {NS} xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 120 60" width="120" height="60">'
    '<defs><linearGradient id="g"><stop offset="0" stop-color="#ff0000"/><stop offset="1" stop-color="blue"/>'
    "</linearGradient></defs>"
    '<rect x="0" y="0" width="120" height="60" fill="url(#g)" rx="8"/>'
    '<path d="M10 10 L50 50 Z" stroke="#000" stroke-width="2" fill="none"/>'
    "</svg>"
)


def sanitized(markup: str) -> SanitizedSvg:
    return sanitize_svg(markup.encode("utf-8"))


def reason_for(markup: str | bytes) -> str:
    data = markup.encode("utf-8") if isinstance(markup, str) else markup
    with pytest.raises(SvgUnsafeError) as raised:
        sanitize_svg(data)
    return raised.value.reason


def test_a_plain_logo_keeps_its_shapes_paint_and_size() -> None:
    result = sanitized(LOGO)
    assert result.width == 120
    assert result.height == 60
    assert 'fill="url(#g)"' in result.markup
    assert "<linearGradient" in result.markup
    assert result.markup.startswith(
        '<svg height="60" viewBox="0 0 120 60" width="120" xmlns="http://www.w3.org/2000/svg">'
    )
    assert len(result.sha256) == 64


def test_the_output_is_rebuilt_never_the_original_bytes() -> None:
    noisy = LOGO.replace("<defs>", "<!-- note --><?pi data?><defs>")
    result = sanitized(noisy)
    assert "note" not in result.markup
    assert "<?" not in result.markup
    assert result == sanitized(LOGO)


@pytest.mark.parametrize(
    ("markup", "reason"),
    [
        (f"<svg {NS} viewBox='0 0 1 1'><script>alert(1)</script><rect width='1' height='1'/></svg>", "svg_script"),
        (f"<svg {NS} viewBox='0 0 1 1' onload='alert(1)'><rect width='1' height='1'/></svg>", "svg_event_handler"),
        (f"<svg {NS} viewBox='0 0 1 1'><rect width='1' height='1' onclick='x()'/></svg>", "svg_event_handler"),
        (
            f"<svg {NS} viewBox='0 0 1 1'><foreignObject><div>x</div></foreignObject>"
            "<rect width='1' height='1'/></svg>",
            "svg_foreign_content",
        ),
        (f"<svg {NS} viewBox='0 0 1 1'><text>Brand</text></svg>", "svg_text_unsupported"),
        (
            f"<svg {NS} viewBox='0 0 1 1'><metadata><script>x</script></metadata><rect width='1' height='1'/></svg>",
            "svg_script",
        ),
        (
            f"<svg {NS} viewBox='0 0 1 1'><rect width='1' height='1' fill='url(https://evil.example/x)'/></svg>",
            "svg_external_reference",
        ),
        (
            f"<svg {NS} xmlns:xlink='http://www.w3.org/1999/xlink' viewBox='0 0 1 1'>"
            "<linearGradient id='g' xlink:href='https://evil.example/g.svg'/><rect width='1' height='1'/></svg>",
            "svg_external_reference",
        ),
        (f"<svg {NS} viewBox='0 0 1 1'><rect width='1' height='1' fill='URL (evil)'/></svg>", "svg_external_reference"),
        (f"<html {NS}><rect width='1' height='1'/></html>", "svg_not_svg"),
        ("<svg viewBox='0 0 1 1'><rect width='1' height='1'/></svg>", "svg_not_svg"),
        (f"<svg {NS} viewBox='0 0 1 1'><g/></svg>", "svg_empty"),
        (f"<svg {NS}><rect width='1' height='1'/></svg>", "svg_dimensions_invalid"),
        (f"<svg {NS} viewBox='0 0 0 10'><rect width='1' height='1'/></svg>", "svg_dimensions_invalid"),
        (f"<svg {NS} viewBox='0 0 1 1'><rect width='1' height='1'>", "svg_malformed"),
        (f"<svg {NS} viewBox='0 0 1 1'><path d='M0 0 url(x)'/></svg>", "svg_malformed"),
    ],
)
def test_dangerous_or_unusable_documents_are_refused(markup: str, reason: str) -> None:
    assert reason_for(markup) == reason


def test_entity_expansion_and_doctypes_are_refused() -> None:
    bomb = (
        '<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;">]>'
        f"<svg {NS} viewBox='0 0 1 1'><rect width='1' height='1'/></svg>"
    )
    assert reason_for(bomb) == "svg_dtd_forbidden"
    external = (
        '<?xml version="1.0"?><!DOCTYPE svg SYSTEM "file:///etc/passwd">'
        f"<svg {NS} viewBox='0 0 1 1'><rect width='1' height='1'/></svg>"
    )
    assert reason_for(external) == "svg_dtd_forbidden"


def test_compressed_oversized_and_non_utf8_sources_are_refused() -> None:
    assert reason_for(gzip.compress(LOGO.encode())) == "svg_compressed"
    assert reason_for(b"<svg" + b" " * MAX_SVG_BYTES) == "svg_too_large"
    assert reason_for(b"<svg \xff\xfe>") == "svg_not_utf8"
    latin = f'<?xml version="1.0" encoding="ISO-8859-1"?><svg {NS} viewBox="0 0 1 1"><rect width="1" height="1"/></svg>'
    assert reason_for(latin) == "svg_not_utf8"


def test_deep_nesting_is_refused() -> None:
    nested = "<g>" * (MAX_DEPTH + 1) + "<rect width='1' height='1'/>" + "</g>" * (MAX_DEPTH + 1)
    assert reason_for(f"<svg {NS} viewBox='0 0 1 1'>{nested}</svg>") == "svg_too_deep"


def test_disallowed_elements_and_attributes_are_dropped() -> None:
    markup = (
        f"<svg {NS} xmlns:inkscape='http://www.inkscape.org/namespaces/inkscape' viewBox='0 0 10 10' version='1.1'>"
        "<title>Secret note</title><image href='data:image/png;base64,AAAA'/><use href='#r'/>"
        "<inkscape:layer><rect width='1' height='1'/></inkscape:layer>"
        "<rect id='r' width='10' height='10' fill='javascript:alert(1)' inkscape:label='x' style='fill:#00ff00'/>"
        "</svg>"
    )
    result = sanitized(markup)
    for forbidden in ("Secret", "image", "use", "inkscape", "javascript", "version"):
        assert forbidden not in result.markup
    assert 'fill="#00ff00"' in result.markup
    assert result.dropped_elements >= 4
    assert result.dropped_attributes >= 2


def test_class_styles_are_inlined_and_unsafe_declarations_dropped() -> None:
    markup = (
        f"<svg {NS} viewBox='0 0 10 10'><style>.a{{fill:#123456;stroke:url(http://x)}} "
        "@import url(evil.css); g rect{fill:red} .b,.c{opacity:0.5}</style>"
        "<rect class='a b' width='10' height='10' fill='black'/></svg>"
    )
    result = sanitized(markup)
    assert 'fill="#123456"' in result.markup
    assert 'opacity="0.5"' in result.markup
    assert "stroke" not in result.markup
    assert "style" not in result.markup
    assert "class" not in result.markup


def test_references_to_missing_ids_are_dropped() -> None:
    markup = (
        f"<svg {NS} viewBox='0 0 10 10'><rect width='10' height='10' fill='url(#nowhere)' clip-path='url(#c)'/></svg>"
    )
    result = sanitized(markup)
    assert "url(" not in result.markup


def test_absolute_dimensions_win_over_the_view_box() -> None:
    result = sanitized(f"<svg {NS} viewBox='0 0 10 5' width='200px' height='100'><rect width='10' height='5'/></svg>")
    assert (result.width, result.height) == (200, 100)
    relative = sanitized(f"<svg {NS} viewBox='0 0 10 5' width='100%'><rect width='10' height='5'/></svg>")
    assert (relative.width, relative.height) == (10, 5)
