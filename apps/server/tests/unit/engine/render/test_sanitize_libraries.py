from tests.library_support import FAKE_SHA384, fixture_rules

from motionile.engine.render.library_rules import (
    document_libraries,
    document_needs_webgl,
    library_path_of,
    load_library_rules,
)
from motionile.engine.render.sanitize import sanitize_composition

BASE = "https://runtime.motionile.local/v1.2/"
LIBRARIES = f"{BASE}libraries/"
INTEGRITY = f"sha384-{FAKE_SHA384}"


def document(*head: str) -> str:
    return "\n".join(
        [
            "<!doctype html>",
            "<html><head>",
            f'<link rel="stylesheet" href="{BASE}base.css">',
            *head,
            f'<script src="{BASE}motionile.js"></script>',
            '</head><body><main class="mo-stage"><section data-scene="a"></section></main>',
            "<script>Motionile.composition({ aspects: ['16:9'], scenes: [] });</script>",
            "</body></html>",
        ]
    )


def script(path: str, integrity: str | None = INTEGRITY) -> str:
    attribute = "" if integrity is None else f' integrity="{integrity}" crossorigin="anonymous"'
    return f'<script src="{LIBRARIES}{path}"{attribute}></script>'


def codes(html: str) -> list[str]:
    return [finding.code for finding in sanitize_composition(html, scene_ids=["a"], libraries=fixture_rules()).errors]


def test_registry_files_with_matching_integrity_are_kept_and_recorded() -> None:
    html = document(
        f'<link rel="stylesheet" href="{LIBRARIES}katex@0.19.1/katex.min.css" integrity="{INTEGRITY}">',
        script("gsap@3.15.0/gsap.min.js"),
        script("three@0.186.1/three.min.js"),
    )

    result = sanitize_composition(html, scene_ids=["a"], libraries=fixture_rules())

    assert result.errors == ()
    assert result.libraries == ("katex", "gsap", "three")
    assert result.webgl is True
    assert result.runtime_version == "v1.2"
    assert "three.min.js" in result.html


def test_documents_without_webgl_libraries_do_not_need_webgl() -> None:
    result = sanitize_composition(
        document(script("gsap@3.15.0/gsap.min.js"), script("d3@1.0.0/d3.min.js")),
        scene_ids=["a"],
        libraries=fixture_rules(),
    )

    assert result.webgl is False
    assert result.libraries == ("gsap", "d3")


def test_unknown_library_files_are_refused_and_stripped() -> None:
    html = document(
        script("three@0.186.1/three.module.js"),
        script("jquery@3.7.1/jquery.min.js"),
        script("three@0.186.1/../gsap@3.15.0/gsap.min.js"),
    )

    result = sanitize_composition(html, scene_ids=["a"], libraries=fixture_rules())

    assert [finding.code for finding in result.errors] == ["library_unknown"] * 3
    assert "jquery" not in result.html
    assert "three.module.js" not in result.html


def test_missing_or_wrong_integrity_is_refused() -> None:
    missing = document(script("d3@1.0.0/d3.min.js", None))
    wrong = document(script("d3@1.0.0/d3.min.js", "sha384-" + "B" * 64))
    other_algorithm = document(script("d3@1.0.0/d3.min.js", "sha256-" + FAKE_SHA384))

    assert codes(missing) == ["library_integrity"]
    assert codes(wrong) == ["library_integrity"]
    assert codes(other_algorithm) == ["library_integrity"]


def test_mixing_library_files_with_another_runtime_is_refused() -> None:
    html = document(script("d3@1.0.0/d3.min.js")).replace(
        f"{BASE}motionile.js", "https://runtime.motionile.local/v1.1/motionile.js"
    )

    assert "forbidden_url" in codes(html)


def test_documents_without_library_urls_never_load_the_registry() -> None:
    html = document()

    result = sanitize_composition(html, scene_ids=["a"])

    assert result.libraries == ()
    assert result.webgl is False


def test_library_urls_are_found_in_documents() -> None:
    html = document(
        script("gsap@3.15.0/gsap.min.js"), script("three@0.186.1/three.min.js"), script("d3@1.0.0/d3.min.js")
    )

    assert document_libraries(html) == ("gsap", "three", "d3")
    assert document_needs_webgl(html, fixture_rules()) is True
    assert document_needs_webgl(document(script("d3@1.0.0/d3.min.js")), fixture_rules()) is False
    assert document_libraries(document()) == ()


def test_library_paths_are_recognised_only_on_the_runtime_origin() -> None:
    assert library_path_of(f"{LIBRARIES}d3@1.0.0/d3.min.js") == "d3@1.0.0/d3.min.js"
    assert library_path_of(f"{LIBRARIES}d3%401.0.0/d3.min.js") == "d3@1.0.0/d3.min.js"
    assert library_path_of("https://runtime.motionile.local:443/v1.2/libraries/x") == "x"
    assert library_path_of("http://runtime.motionile.local/v1.2/libraries/x") is None
    assert library_path_of("https://evil.example/v1.2/libraries/x") is None
    assert library_path_of(f"{BASE}motionile.js") is None
    assert library_path_of("https://runtime.motionile.local:99999/") is None


def test_the_real_rules_match_the_registry_files() -> None:
    rules = load_library_rules()

    three = rules.get("three")
    assert three is not None
    assert three.webgl is True
    assert three.draws_on_canvas is True
    assert rules.file_for_url(three.files[0].url) == (three, three.files[0])
    assert rules.needs_webgl(["d3", "katex"]) is False
    assert rules.draws_on_canvas(["canvas2d"]) is True
    assert rules.draws_on_canvas(["lottie", "d3"]) is False
    assert rules.ordered(["three", "gsap", "unknown"])[0].name == "gsap"


def test_lottie_auto_registration_classes_are_stripped_when_lottie_loads() -> None:
    body = '<section data-scene="a"><div class="icon lottie"></div><div class="bodymovin"></div></section>'
    html = document(script("lottie@5.13.0/lottie_light.min.js")).replace('<section data-scene="a"></section>', body)

    result = sanitize_composition(html, scene_ids=["a"], libraries=fixture_rules())

    assert [finding.code for finding in result.errors] == ["forbidden_attribute", "forbidden_attribute"]
    assert 'lottie"' not in result.html
    assert "bodymovin" not in result.html


def test_lottie_classes_are_left_alone_without_lottie() -> None:
    body = '<section data-scene="a"><div class="lottie"></div></section>'
    html = document().replace('<section data-scene="a"></section>', body)

    assert sanitize_composition(html, scene_ids=["a"]).errors == ()
