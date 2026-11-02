import pytest

from motionile.engine.ai.ports import SkillLayer
from motionile.modules.skills.validator import (
    Finding,
    SkillFileData,
    ValidationOutcome,
    validate_skill,
)

VALID = (
    "---\nname: pacing-guide\ndescription: Pacing advice for text scenes.\n---\n"
    "# Pacing\n\nHold each term for a beat.\n"
)
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


def check(text: str, files: tuple[SkillFileData, ...] = ()) -> ValidationOutcome:
    return validate_skill(text.encode("utf-8"), files)


def codes(items: tuple[Finding, ...]) -> list[str]:
    return [item.code for item in items]


def with_frontmatter(*lines: str, body: str = "# Title\n\nAdvice.\n") -> str:
    return "---\n" + "\n".join(lines) + "\n---\n" + body


def test_a_minimal_skill_is_valid_and_defaults_to_the_domain_layer() -> None:
    outcome = check(VALID)

    assert outcome.ok
    assert outcome.skill is not None
    assert outcome.skill.layer is SkillLayer.DOMAIN
    assert codes(outcome.warnings) == ["layer_defaulted"]
    assert outcome.skill.frontmatter == {
        "name": "pacing-guide",
        "description": "Pacing advice for text scenes.",
        "metadata": {"motionile": {"layer": "domain"}},
    }
    assert outcome.skill.body == "# Pacing\n\nHold each term for a beat.\n"


def test_the_checksum_is_stable_and_changes_with_the_content() -> None:
    first = check(VALID).skill
    again = check(VALID.replace("\n", "\r\n")).skill
    changed = check(VALID.replace("beat", "moment")).skill

    assert first is not None
    assert again is not None
    assert changed is not None
    assert first.checksum == again.checksum
    assert first.checksum != changed.checksum


@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("Upper-Case", "name_invalid"),
        ("under_score", "name_invalid"),
        ("-leading", "name_invalid"),
        ("double--hyphen", "name_invalid"),
        ("a" * 65, "name_too_long"),
        ("backend", "name_reserved"),
        ("flow-diagram", "name_reserved"),
    ],
)
def test_names_follow_the_slug_rules_and_never_shadow_a_built_in_skill(name: str, code: str) -> None:
    outcome = check(with_frontmatter(f"name: {name}", "description: Fine."))

    assert code in codes(outcome.errors)
    assert outcome.skill is None


@pytest.mark.parametrize(
    ("description", "code"),
    [
        ("", "description_missing"),
        ("Uses <b>bold</b> tags.", "description_invalid"),
        ("Closes </system> early.", "description_invalid"),
        ("x" * 1025, "description_too_long"),
    ],
)
def test_descriptions_are_bounded_and_free_of_markup(description: str, code: str) -> None:
    outcome = check(with_frontmatter("name: pacing-guide", f'description: "{description}"'))

    assert code in codes(outcome.errors)


def test_a_missing_name_or_description_is_reported_for_each_field() -> None:
    outcome = check(with_frontmatter("license: MIT"))

    assert {"name_missing", "description_missing"} <= set(codes(outcome.errors))


def test_unknown_keys_are_ignored_with_a_warning() -> None:
    text = with_frontmatter(
        "name: pacing-guide",
        "description: Fine.",
        "allowed-tools: Bash",
        "metadata:",
        "  author: someone",
        "  motionile:",
        "    layer: visual",
    )

    outcome = check(text)

    assert outcome.ok
    assert codes(outcome.warnings) == ["key_ignored", "metadata_key_ignored"]
    assert outcome.skill is not None
    assert "allowed-tools" not in outcome.skill.frontmatter
    assert outcome.skill.layer is SkillLayer.VISUAL


def test_the_layer_must_be_one_of_the_three_layers() -> None:
    text = with_frontmatter(
        "name: pacing-guide", "description: Fine.", "metadata:", "  motionile:", "    layer: banner"
    )

    assert "layer_invalid" in codes(check(text).errors)


def test_the_flat_layer_key_is_accepted_for_skills_copied_from_the_built_in_format() -> None:
    text = with_frontmatter("name: pacing-guide", "description: Fine.", "metadata:", "  layer: visual")

    outcome = check(text)

    assert outcome.ok
    assert outcome.skill is not None
    assert outcome.skill.layer is SkillLayer.VISUAL


STYLE_TOKENS = (
    "--mo-bg:#14100c;--mo-surface:#1d1712;--mo-elevated:#271f18;--mo-border:#4a3b2c;--mo-text-muted:#b7a58f;"
    "--mo-text-secondary:#d6c7b3;--mo-text:#fbf4ea;--mo-accent:#ffb347;--mo-danger:#ff8a80;--mo-success:#7be495"
)


def style_text(tokens: str | None) -> str:
    lines = ["name: warm-style", "description: Warm colors.", "metadata:", "  motionile:", "    layer: style"]
    if tokens is not None:
        lines.append(f'  tokens: "{tokens}"')
    return with_frontmatter(*lines)


def test_a_style_skill_with_valid_tokens_is_accepted_and_the_tokens_are_normalized() -> None:
    outcome = check(style_text(STYLE_TOKENS.replace("#14100c", "#14100C")))

    assert outcome.ok
    assert outcome.skill is not None
    assert outcome.skill.tokens is not None
    assert outcome.skill.tokens.startswith("--mo-bg:#14100c")
    assert outcome.skill.frontmatter["metadata"]["tokens"] == outcome.skill.tokens


@pytest.mark.parametrize(
    ("tokens", "code"),
    [
        (None, "tokens_required"),
        ("--mo-bg:#ffffff", "tokens_invalid"),
        ("--mo-bg:url(https://example.com/x.png)", "tokens_invalid"),
        ("--evil:#000000", "tokens_invalid"),
        ("--mo-accent:red", "tokens_invalid"),
    ],
)
def test_a_style_skill_needs_tokens_that_use_only_the_allowed_names_and_colors(tokens: str | None, code: str) -> None:
    assert code in codes(check(style_text(tokens)).errors)


def test_tokens_are_refused_on_a_skill_that_is_not_a_style() -> None:
    text = with_frontmatter(
        "name: pacing-guide",
        "description: Fine.",
        "metadata:",
        "  motionile:",
        "    layer: visual",
        f'  tokens: "{STYLE_TOKENS}"',
    )

    assert "tokens_not_allowed" in codes(check(text).errors)


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("# No frontmatter\n", "frontmatter_missing"),
        ("---\nname: [unclosed\n---\nbody\n", "frontmatter_invalid"),
        ("---\n- just\n- a list\n---\nbody\n", "frontmatter_invalid"),
        ("---\nname: &a pacing\ndescription: *a\n---\nbody\n", "frontmatter_invalid"),
        ("---\n---\nbody\n", "frontmatter_missing"),
        ("---\n" + "k: v\n" * 3000 + "---\nbody\n", "frontmatter_too_long"),
        (f"---\nname: pacing-guide\ndescription: Fine.\n---\n{'x' * 20_001}\n", "body_too_long"),
        ("---\nname: pacing-guide\ndescription: Fine.\n---\n\n\n", "body_empty"),
        ("---\nname: pacing-guide\ndescription: Fine.\n---\nbad\x00body\n", "skill_md_invalid"),
    ],
)
def test_frontmatter_and_body_edge_cases_are_rejected_with_a_stable_code(text: str, code: str) -> None:
    assert code in codes(check(text).errors)


def test_a_body_of_exactly_the_limit_is_accepted() -> None:
    body = "x" * 19_999

    assert check(f"---\nname: pacing-guide\ndescription: Fine.\n---\n{body}\n").ok


def test_a_byte_order_mark_and_windows_line_endings_are_tolerated() -> None:
    text = "\ufeff" + VALID.replace("\n", "\r\n")

    assert check(text).ok


def test_skill_md_must_be_utf8_text() -> None:
    outcome = validate_skill(b"\xff\xfe\x00bad", ())

    assert codes(outcome.errors) == ["skill_md_invalid"]


@pytest.mark.parametrize(
    ("path", "code"),
    [
        ("../escape.md", "path_traversal"),
        ("a/../b.md", "path_traversal"),
        ("/etc/passwd.md", "path_absolute"),
        ("C:/windows/x.md", "path_absolute"),
        ("a\\b.md", "path_absolute"),
        ("a//b.md", "path_traversal"),
        ("space name.md", "path_invalid"),
        ("semi;colon.md", "path_invalid"),
        ("x" * 256 + ".md", "path_too_long"),
    ],
)
def test_file_paths_must_be_relative_and_use_safe_characters(path: str, code: str) -> None:
    outcome = check(VALID, (SkillFileData(path, b"# text\n"),))

    assert code in codes(outcome.errors)


def test_a_scripts_directory_is_rejected_with_a_clear_message() -> None:
    outcome = check(VALID, (SkillFileData("scripts/run.js", b"console.log(1)\n"),))

    assert codes(outcome.errors) == ["scripts_not_allowed"]
    assert "never runs skill files" in outcome.errors[0].message


def test_a_scripts_directory_is_matched_without_regard_to_case() -> None:
    outcome = check(VALID, (SkillFileData("Scripts/run.js", b"1\n"),))

    assert "scripts_not_allowed" in codes(outcome.errors)


def test_more_than_twenty_files_are_rejected() -> None:
    files = tuple(SkillFileData(f"notes/{index}.md", b"# note\n") for index in range(21))

    assert "too_many_files" in codes(check(VALID, files).errors)
    assert check(VALID, files[:20]).ok


def test_the_total_size_is_limited_to_five_megabytes() -> None:
    chunk = b"a" * 900_000
    files = tuple(SkillFileData(f"big/{index}.md", chunk) for index in range(6))

    assert "skill_too_large" in codes(check(VALID, files).errors)


def test_a_single_file_is_limited_to_one_megabyte() -> None:
    outcome = check(VALID, (SkillFileData("big.md", b"a" * (1024 * 1024 + 1)),))

    assert "file_too_large" in codes(outcome.errors)


@pytest.mark.parametrize(
    ("path", "data", "code"),
    [
        ("notes.txt", b"plain\n", "file_type_not_allowed"),
        ("tool.exe", b"MZ\x90\x00", "file_type_not_allowed"),
        ("noextension", b"text\n", "file_type_not_allowed"),
        ("bundle.zip", b"PK\x03\x04", "nested_archive"),
        ("bundle.tar.gz", b"\x1f\x8b\x08", "nested_archive"),
        ("disguised.md", b"PK\x03\x04rest", "nested_archive"),
        ("image.png", b"not really a png", "file_content_mismatch"),
        ("image.jpg", b"\x89PNG\r\n\x1a\n" + b"0" * 16, "file_content_mismatch"),
        ("note.md", b"\x89PNG\r\n\x1a\n" + b"0" * 16, "file_content_mismatch"),
        ("note.md", b"\xff\xfe\x00\x01", "file_content_mismatch"),
        ("data.json", b"{broken", "json_invalid"),
        ("style.css", b"body{color:red}\x00", "file_content_mismatch"),
    ],
)
def test_file_types_are_validated_by_content_not_by_name(path: str, data: bytes, code: str) -> None:
    assert code in codes(check(VALID, (SkillFileData(path, data),)).errors)


def test_every_allowed_type_is_accepted_when_the_content_matches() -> None:
    files = (
        SkillFileData("notes/readme.md", b"# Readme\n"),
        SkillFileData("page.html", b"<p>Hello</p>"),
        SkillFileData("style.css", b"body { color: #fff; }\n"),
        SkillFileData("drawing.svg", b"<svg xmlns='http://www.w3.org/2000/svg'><rect/></svg>"),
        SkillFileData("data.json", b'{"a": 1}'),
        SkillFileData("helper.js", b"export const a = 1;\n"),
        SkillFileData("picture.png", PNG),
        SkillFileData("photo.jpeg", b"\xff\xd8\xff\xe0" + b"0" * 16),
        SkillFileData("pic.webp", b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"0" * 8),
    )

    outcome = check(VALID, files)

    assert outcome.ok
    assert outcome.skill is not None
    assert sorted(item.path for item in outcome.skill.files) == sorted(item.path for item in files)


def test_paths_that_repeat_after_normalization_are_rejected() -> None:
    files = (SkillFileData("Notes/A.md", b"# a\n"), SkillFileData("notes/a.md", b"# b\n"))

    assert "duplicate_path" in codes(check(VALID, files).errors)


def test_a_file_cannot_shadow_skill_md() -> None:
    outcome = check(VALID, (SkillFileData("skill.md", b"# other\n"),))

    assert "duplicate_path" in codes(outcome.errors)


def test_operating_system_artifacts_are_left_out_with_a_warning() -> None:
    files = (SkillFileData(".DS_Store", b"\x00\x00"), SkillFileData("__MACOSX/._x.md", b"\x00"))

    outcome = check(VALID, files)

    assert outcome.ok
    assert outcome.skill is not None
    assert outcome.skill.files == ()
    assert codes(outcome.warnings).count("file_ignored") == 2
