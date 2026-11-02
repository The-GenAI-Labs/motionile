import io

import pytest
from PIL import Image

from motionile.modules.skills.sanitize import inspect_outcome
from motionile.modules.skills.validator import SkillFileData, ValidationOutcome, validate_skill

SKILL_MD = (
    b"---\nname: pacing-guide\ndescription: Pacing advice.\nmetadata:\n  motionile:\n    layer: visual\n---\nbody\n"
)
SVG_OPEN = "<svg xmlns='http://www.w3.org/2000/svg' width='10' height='10'>"


def inspect(path: str, data: bytes) -> ValidationOutcome:
    return inspect_outcome(validate_skill(SKILL_MD, (SkillFileData(path, data),)))


def codes(outcome: ValidationOutcome) -> list[str]:
    return [item.code for item in outcome.errors]


def image_bytes(fmt: str, size: tuple[int, int] = (8, 8)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, (200, 30, 30)).save(buffer, format=fmt)
    return buffer.getvalue()


def test_clean_svg_html_and_css_pass_untouched() -> None:
    files = (
        SkillFileData("a.svg", f"{SVG_OPEN}<rect width='4' height='4' fill='#fff'/></svg>".encode()),
        SkillFileData("b.html", b"<h1>Title</h1><p>Text</p>"),
        SkillFileData("c.css", b".bar { fill: var(--mo-accent); font-size: 28px; }"),
    )

    outcome = inspect_outcome(validate_skill(SKILL_MD, files))

    assert outcome.ok
    assert outcome.skill is not None
    assert outcome.skill.files[0].data.startswith(b"<svg")


@pytest.mark.parametrize(
    "svg",
    [
        f"{SVG_OPEN}<script>alert(1)</script></svg>",
        f"{SVG_OPEN}<foreignObject><div>x</div></foreignObject></svg>",
        f"{SVG_OPEN}<rect onload='x()'/></svg>",
        f"{SVG_OPEN}<a href='javascript:alert(1)'><rect/></a></svg>",
        f"{SVG_OPEN}<image href='https://evil.example/x.png'/></svg>",
        f"{SVG_OPEN}<style>@import url(https://evil.example/x.css);</style></svg>",
        f"{SVG_OPEN}<rect style='fill:url(https://evil.example/x)'/></svg>",
        '<!DOCTYPE svg [<!ENTITY x "y">]><svg xmlns="http://www.w3.org/2000/svg"/>',
        "<svg",
        "<html><body>not svg</body></html>",
    ],
)
def test_unsafe_svg_is_rejected(svg: str) -> None:
    assert "svg_unsafe" in codes(inspect("bad.svg", svg.encode()))


@pytest.mark.parametrize(
    "html",
    [
        "<p>hi</p><script>alert(1)</script>",
        "<p onclick='x()'>hi</p>",
        "<img src='https://evil.example/pixel.png'>",
        "<a href='javascript:alert(1)'>x</a>",
        "<iframe src='https://evil.example'></iframe>",
        "<form action='https://evil.example'><input></form>",
        "<link rel='stylesheet' href='https://evil.example/x.css'>",
        "<meta http-equiv='refresh' content='0;url=https://evil.example'>",
    ],
)
def test_unsafe_html_is_rejected(html: str) -> None:
    found = codes(inspect("bad.html", html.encode()))

    assert "html_script" in found or "html_unsafe" in found


def test_a_script_element_is_rejected_even_when_it_looks_harmless() -> None:
    assert "html_script" in codes(inspect("bad.html", b"<script>var a = 1;</script>"))


@pytest.mark.parametrize(
    "css",
    [
        "@import url(https://evil.example/x.css);",
        ".a { background: url(https://evil.example/x.png); }",
        ".a { background: url('//evil.example/x.png'); }",
    ],
)
def test_css_with_external_references_is_rejected(css: str) -> None:
    assert "css_unsafe" in codes(inspect("bad.css", css.encode()))


def test_real_images_in_each_format_pass() -> None:
    for fmt, name in (("PNG", "a.png"), ("JPEG", "a.jpg"), ("WEBP", "a.webp")):
        assert inspect(name, image_bytes(fmt)).ok, fmt


def test_a_truncated_image_with_valid_magic_bytes_is_rejected() -> None:
    truncated = image_bytes("PNG")[:40]

    assert "image_invalid" in codes(inspect("a.png", truncated))


def test_an_image_with_the_wrong_format_for_its_extension_is_rejected() -> None:
    assert "file_content_mismatch" in codes(inspect("a.png", image_bytes("JPEG")))


def test_an_image_with_too_many_pixels_is_rejected() -> None:
    assert "image_too_large" in codes(inspect("big.png", image_bytes("PNG", (4100, 4100))))
