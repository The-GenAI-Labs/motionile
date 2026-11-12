import hashlib
import json
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, cast

import yaml
from yaml.nodes import MappingNode, Node, SequenceNode

from motionile.engine.ai.formats.spec import FORMAT_BASE_KEY, FORMAT_METADATA_KEY, FORMAT_SLUGS, user_format_base
from motionile.engine.ai.ports import SkillLayer
from motionile.engine.ai.scenes.style_tokens import StyleTokenError, parse_style_tokens
from motionile.engine.ai.skills.loader import SHIPPED_SKILLS
from motionile.modules.skills.user_domain import (
    EXTENSION_KINDS,
    MAX_BODY_CHARACTERS,
    MAX_DESCRIPTION_LENGTH,
    MAX_FILE_BYTES,
    MAX_FILES,
    MAX_FORMAT_BODY_CHARACTERS,
    MAX_FRONTMATTER_CHARACTERS,
    MAX_LICENSE_LENGTH,
    MAX_NAME_LENGTH,
    MAX_PATH_LENGTH,
    MAX_TOKENS_LENGTH,
    MAX_TOTAL_BYTES,
    SKILL_FILE_NAME,
    FileKind,
)

FRONTMATTER: Final = re.compile(r"\A---[ \t]*\n(?P<frontmatter>.*?)\n---[ \t]*(?:\n(?P<body>.*))?\Z", re.DOTALL)
NAME_PATTERN: Final = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
SEGMENT_PATTERN: Final = re.compile(r"^[A-Za-z0-9._-]+$")
XML_TAG: Final = re.compile(r"<[^<>]{1,200}>")
PNG_MAGIC: Final = b"\x89PNG\r\n\x1a\n"
JPEG_MAGIC: Final = b"\xff\xd8\xff"
RIFF_MAGIC: Final = b"RIFF"
WEBP_MARKER: Final = b"WEBP"
WEBP_MARKER_OFFSET: Final = 8
ARCHIVE_MAGICS: Final = (
    b"PK\x03\x04",
    b"PK\x05\x06",
    b"\x1f\x8b",
    b"BZh",
    b"\xfd7zXZ\x00",
    b"7z\xbc\xaf\x27\x1c",
    b"Rar!\x1a\x07",
    b"\x28\xb5\x2f\xfd",
)
ARCHIVE_EXTENSIONS: Final = frozenset({"zip", "gz", "tgz", "tar", "bz2", "xz", "7z", "rar", "jar", "zst", "whl"})
IGNORED_NAMES: Final = frozenset({".ds_store", "thumbs.db", "desktop.ini"})
IGNORED_DIRECTORIES: Final = frozenset({"__macosx"})
SCRIPTS_DIRECTORY: Final = "scripts"
KNOWN_KEYS: Final = frozenset({"name", "description", "license", "metadata"})
KNOWN_METADATA_KEYS: Final = frozenset({"motionile", "tokens", "layer", FORMAT_METADATA_KEY})
SYSTEM_SLUGS: Final = frozenset(slug for slugs in SHIPPED_SKILLS.values() for slug in slugs)
DEFAULT_LAYER: Final = SkillLayer.DOMAIN
ALLOWED_CONTROL: Final = frozenset({"\n", "\t"})
MAX_WARNING_NAMES: Final = 10
YAML_WIDTH: Final = 10_000


@dataclass(frozen=True, slots=True)
class Finding:
    code: str
    message: str
    path: str | None = None

    def as_json(self) -> dict[str, str]:
        payload = {"code": self.code, "message": self.message}
        if self.path is not None:
            payload["path"] = self.path
        return payload


@dataclass(frozen=True, slots=True)
class SkillFileData:
    path: str
    data: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class ValidatedFile:
    path: str
    kind: FileKind
    data: bytes = field(repr=False)
    sha256: bytes

    @property
    def size(self) -> int:
        return len(self.data)


@dataclass(frozen=True, slots=True)
class ParsedSkill:
    name: str
    description: str
    layer: SkillLayer
    license: str | None
    tokens: str | None
    body: str
    frontmatter: dict[str, Any]
    files: tuple[ValidatedFile, ...]
    checksum: bytes
    warnings: tuple[Finding, ...] = ()


@dataclass(frozen=True, slots=True)
class ValidationOutcome:
    errors: tuple[Finding, ...]
    warnings: tuple[Finding, ...]
    skill: ParsedSkill | None = None

    @property
    def ok(self) -> bool:
        return not self.errors and self.skill is not None


@dataclass(frozen=True, slots=True)
class Fields:
    name: str
    description: str
    layer: SkillLayer
    license: str | None
    tokens: str | None
    format_base: str | None = None


def normalize_text(raw: str) -> str:
    return raw.removeprefix("﻿").replace("\r\n", "\n").replace("\r", "\n")


def has_control_characters(text: str) -> bool:
    return any(unicodedata.category(character) == "Cc" and character not in ALLOWED_CONTROL for character in text)


def decode_text(data: bytes) -> str | None:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if has_control_characters(text.replace("\r", "")):
        return None
    return text


def split_skill_md(text: str) -> tuple[str, str] | None:
    match = FRONTMATTER.match(text)
    if match is None:
        return None
    return match["frontmatter"], match["body"] or ""


def has_alias(node: Node) -> bool:
    seen: set[int] = set()
    stack: list[Node] = [node]
    while stack:
        current = stack.pop()
        if id(current) in seen:
            return True
        seen.add(id(current))
        if isinstance(current, MappingNode):
            for key, value in cast("list[tuple[Node, Node]]", current.value):
                stack.extend((key, value))
        elif isinstance(current, SequenceNode):
            stack.extend(cast("list[Node]", current.value))
    return False


def construct_document(text: str) -> object | Finding:
    loader = yaml.SafeLoader(text)
    try:
        node = loader.get_single_node()
        if node is None:
            return Finding("frontmatter_invalid", "The frontmatter is empty.")
        if has_alias(node):
            return Finding("frontmatter_invalid", "YAML anchors and aliases are not allowed in the frontmatter.")
        return cast("object", yaml.safe_load(text))
    except (yaml.YAMLError, RecursionError, ValueError):
        return Finding("frontmatter_invalid", "The frontmatter is not valid YAML.")
    finally:
        loader.dispose()


def load_frontmatter(text: str) -> Mapping[str, object] | Finding:
    if len(text) > MAX_FRONTMATTER_CHARACTERS:
        return Finding("frontmatter_too_long", f"The frontmatter exceeds {MAX_FRONTMATTER_CHARACTERS} characters.")
    data = construct_document(text)
    if isinstance(data, Finding):
        return data
    if not isinstance(data, dict):
        return Finding("frontmatter_invalid", "The frontmatter must be a mapping of keys to values.")
    mapping = cast("dict[object, object]", data)
    if any(not isinstance(key, str) for key in mapping):
        return Finding("frontmatter_invalid", "Every frontmatter key must be text.")
    return cast("dict[str, object]", mapping)


def text_field(raw: Mapping[str, object], key: str, limit: int, errors: list[Finding]) -> str | None:
    value = raw.get(key)
    if value is None:
        errors.append(Finding(f"{key}_missing", f"The frontmatter needs a {key}."))
        return None
    if not isinstance(value, str):
        errors.append(Finding(f"{key}_invalid", f"The {key} must be text."))
        return None
    cleaned = " ".join(value.split()) if key == "description" else value.strip()
    if not cleaned:
        errors.append(Finding(f"{key}_missing", f"The {key} must not be empty."))
        return None
    if len(cleaned) > limit:
        errors.append(Finding(f"{key}_too_long", f"The {key} is longer than {limit} characters."))
        return None
    if has_control_characters(cleaned):
        errors.append(Finding(f"{key}_invalid", f"The {key} contains control characters."))
        return None
    return cleaned


def validate_name(value: str | None, errors: list[Finding]) -> None:
    if value is None:
        return
    if NAME_PATTERN.fullmatch(value) is None:
        errors.append(
            Finding("name_invalid", "The name may contain only lowercase letters, digits and single hyphens.")
        )
    elif value in SYSTEM_SLUGS:
        errors.append(Finding("name_reserved", "The name belongs to a built-in skill; choose another name."))


def validate_description(value: str | None, errors: list[Finding]) -> None:
    if value is not None and XML_TAG.search(value) is not None:
        errors.append(Finding("description_invalid", "The description must not contain XML or HTML tags."))


def optional_license(raw: Mapping[str, object], errors: list[Finding]) -> str | None:
    value = raw.get("license")
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > MAX_LICENSE_LENGTH:
        errors.append(
            Finding("license_invalid", f"The license must be text of at most {MAX_LICENSE_LENGTH} characters.")
        )
        return None
    return value.strip()


def metadata_of(raw: Mapping[str, object], errors: list[Finding]) -> Mapping[str, object]:
    value = raw.get("metadata")
    if value is None:
        return {}
    if not isinstance(value, dict) or any(not isinstance(key, str) for key in cast("dict[object, object]", value)):
        errors.append(Finding("metadata_invalid", "The metadata must be a mapping of text keys."))
        return {}
    return cast("dict[str, object]", value)


def motionile_layer(metadata: Mapping[str, object], errors: list[Finding], warnings: list[Finding]) -> SkillLayer:
    namespaced = metadata.get("motionile")
    candidate: object = None
    if isinstance(namespaced, dict):
        candidate = cast("dict[object, object]", namespaced).get("layer")
    elif namespaced is not None:
        errors.append(Finding("metadata_invalid", "metadata.motionile must be a mapping."))
    if candidate is None:
        candidate = metadata.get("layer")
    if candidate is None:
        warnings.append(
            Finding(
                "layer_defaulted", f"No metadata.motionile.layer was given; the {DEFAULT_LAYER.value} layer is used."
            )
        )
        return DEFAULT_LAYER
    if isinstance(candidate, str) and candidate in {layer.value for layer in SkillLayer}:
        return SkillLayer(candidate)
    errors.append(Finding("layer_invalid", "metadata.motionile.layer must be visual, domain, style or format."))
    return DEFAULT_LAYER


def style_tokens(
    metadata: Mapping[str, object], layer: SkillLayer, name: str | None, errors: list[Finding]
) -> str | None:
    raw = metadata.get("tokens")
    if layer is not SkillLayer.STYLE:
        if raw is not None:
            errors.append(Finding("tokens_not_allowed", "Only style skills carry metadata.tokens."))
        return None
    if not isinstance(raw, str) or not raw.strip():
        errors.append(Finding("tokens_required", "A style skill needs metadata.tokens with its colour declarations."))
        return None
    if len(raw) > MAX_TOKENS_LENGTH:
        errors.append(Finding("tokens_invalid", f"metadata.tokens is longer than {MAX_TOKENS_LENGTH} characters."))
        return None
    try:
        parsed = parse_style_tokens(raw, slug=name or "custom")
    except StyleTokenError as error:
        errors.extend(Finding("tokens_invalid", f"metadata.tokens: {problem}") for problem in error.problems)
        return None
    if not parsed.has_overrides:
        errors.append(Finding("tokens_required", "A style skill needs metadata.tokens with its colour declarations."))
        return None
    return parsed.css_declarations


def format_base_field(metadata: Mapping[str, object], layer: SkillLayer, errors: list[Finding]) -> str | None:
    raw = metadata.get(FORMAT_METADATA_KEY)
    if layer is not SkillLayer.FORMAT:
        if raw is not None:
            errors.append(Finding("format_not_allowed", "Only format skills carry metadata.format."))
        return None
    base = user_format_base(raw)
    if base is None:
        errors.append(
            Finding(
                "format_base_invalid",
                f"A format skill needs metadata.format.base set to one of: {', '.join(FORMAT_SLUGS)}.",
            )
        )
    return base


def ignored_key_warnings(raw: Mapping[str, object], metadata: Mapping[str, object]) -> list[Finding]:
    warnings = [
        Finding("key_ignored", f"The frontmatter key {key!r} is ignored.") for key in sorted(set(raw) - KNOWN_KEYS)
    ]
    warnings.extend(
        Finding("metadata_key_ignored", f"The metadata key {key!r} is ignored.")
        for key in sorted(set(metadata) - KNOWN_METADATA_KEYS)
    )
    return warnings[:MAX_WARNING_NAMES]


def read_fields(raw: Mapping[str, object], errors: list[Finding], warnings: list[Finding]) -> Fields:
    name = text_field(raw, "name", MAX_NAME_LENGTH, errors)
    description = text_field(raw, "description", MAX_DESCRIPTION_LENGTH, errors)
    validate_name(name, errors)
    validate_description(description, errors)
    metadata = metadata_of(raw, errors)
    layer = motionile_layer(metadata, errors, warnings)
    tokens = style_tokens(metadata, layer, name, errors)
    format_base = format_base_field(metadata, layer, errors)
    warnings.extend(ignored_key_warnings(raw, metadata))
    return Fields(name or "", description or "", layer, optional_license(raw, errors), tokens, format_base)


def frontmatter_document(fields: Fields) -> dict[str, Any]:
    metadata: dict[str, Any] = {"motionile": {"layer": fields.layer.value}}
    if fields.tokens is not None:
        metadata["tokens"] = fields.tokens
    if fields.format_base is not None:
        metadata[FORMAT_METADATA_KEY] = {FORMAT_BASE_KEY: fields.format_base}
    document: dict[str, Any] = {"name": fields.name, "description": fields.description, "metadata": metadata}
    if fields.license is not None:
        document["license"] = fields.license
    return document


def render_skill_md(document: Mapping[str, Any], body: str) -> str:
    header = yaml.safe_dump(dict(document), sort_keys=False, allow_unicode=True, width=YAML_WIDTH)
    return f"---\n{header}---\n{body}"


def compose_skill_md(fields: Fields, body: str) -> str:
    return render_skill_md(frontmatter_document(fields), body)


def path_problem(path: str) -> Finding | None:
    if not path or path != path.strip():
        return Finding("path_invalid", "A file path is empty or has surrounding whitespace.", path)
    if "\\" in path or path.startswith("/") or (len(path) > 1 and path[1] == ":"):
        return Finding("path_absolute", "File paths must be relative and use forward slashes.", path)
    if len(path) > MAX_PATH_LENGTH:
        return Finding("path_too_long", f"A file path is longer than {MAX_PATH_LENGTH} characters.", path)
    segments = path.split("/")
    if any(segment in {"", ".", ".."} for segment in segments) or ".." in path:
        return Finding("path_traversal", "File paths must not contain empty, . or .. segments.", path)
    if any(SEGMENT_PATTERN.fullmatch(segment) is None for segment in segments):
        return Finding(
            "path_invalid", "File paths may contain only letters, digits, dots, hyphens and underscores.", path
        )
    return None


def is_ignored_path(path: str) -> bool:
    segments = [segment.lower() for segment in path.split("/")]
    return segments[-1] in IGNORED_NAMES or segments[0] in IGNORED_DIRECTORIES or segments[-1].startswith("._")


def extension_of(path: str) -> str:
    name = path.rsplit("/", 1)[-1]
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def sniff_binary(data: bytes) -> FileKind | None:
    if data.startswith(PNG_MAGIC):
        return FileKind.PNG
    if data.startswith(JPEG_MAGIC):
        return FileKind.JPEG
    if data.startswith(RIFF_MAGIC) and data[WEBP_MARKER_OFFSET : WEBP_MARKER_OFFSET + len(WEBP_MARKER)] == WEBP_MARKER:
        return FileKind.WEBP
    return None


def is_archive(data: bytes) -> bool:
    return data.startswith(ARCHIVE_MAGICS)


def detect_kind(path: str, data: bytes) -> tuple[FileKind | None, Finding | None]:
    extension = extension_of(path)
    if extension in ARCHIVE_EXTENSIONS or is_archive(data):
        return None, Finding("nested_archive", "Archives inside a skill are not allowed.", path)
    declared = EXTENSION_KINDS.get(extension)
    if declared is None:
        return None, Finding(
            "file_type_not_allowed",
            "Only Markdown, HTML, CSS, SVG, PNG, JPEG, WebP, JSON and JavaScript files are allowed.",
            path,
        )
    if not declared.is_text:
        if sniff_binary(data) is not declared:
            return None, Finding("file_content_mismatch", f"The file is not a real {declared.value} image.", path)
        return declared, None
    if sniff_binary(data) is not None or decode_text(data) is None:
        return None, Finding("file_content_mismatch", "The file is not valid UTF-8 text of its declared type.", path)
    return declared, None


def json_problem(path: str, data: bytes) -> Finding | None:
    try:
        json.loads(data)
    except (ValueError, RecursionError):
        return Finding("json_invalid", "The file is not valid JSON.", path)
    return None


def file_findings(
    files: Sequence[SkillFileData], errors: list[Finding], warnings: list[Finding]
) -> list[ValidatedFile]:
    accepted: list[ValidatedFile] = []
    seen: dict[str, str] = {}
    for item in files:
        problem = path_problem(item.path)
        if problem is not None:
            errors.append(problem)
            continue
        if is_ignored_path(item.path):
            warnings.append(Finding("file_ignored", "The file is a system artifact and was left out.", item.path))
            continue
        errors.extend(path_rule_errors(item.path, seen))
        kind, mismatch = detect_kind(item.path, item.data)
        if mismatch is not None:
            errors.append(mismatch)
            continue
        if kind is None:
            continue
        if len(item.data) > MAX_FILE_BYTES:
            errors.append(Finding("file_too_large", f"A file is larger than {MAX_FILE_BYTES} bytes.", item.path))
            continue
        if kind is FileKind.JSON and (broken := json_problem(item.path, item.data)) is not None:
            errors.append(broken)
            continue
        accepted.append(ValidatedFile(item.path, kind, item.data, hashlib.sha256(item.data).digest()))
    return accepted


def path_rule_errors(path: str, seen: dict[str, str]) -> list[Finding]:
    errors: list[Finding] = []
    folded = unicodedata.normalize("NFC", path).casefold()
    if folded.split("/")[0] == SCRIPTS_DIRECTORY and "/" in folded:
        errors.append(
            Finding(
                "scripts_not_allowed",
                "A scripts/ directory is not allowed: Motionile never runs skill files. "
                "Describe the steps in SKILL.md instead.",
                path,
            )
        )
    if folded == SKILL_FILE_NAME.casefold():
        errors.append(Finding("duplicate_path", "SKILL.md is the skill itself and cannot also be a file.", path))
    elif folded in seen:
        errors.append(Finding("duplicate_path", f"The path repeats {seen[folded]} after normalization.", path))
    else:
        seen[folded] = path
    return errors


def totals_findings(skill_md_bytes: int, files: Sequence[SkillFileData], errors: list[Finding]) -> None:
    if len(files) > MAX_FILES:
        errors.append(Finding("too_many_files", f"A skill has at most {MAX_FILES} files besides SKILL.md."))
    total = skill_md_bytes + sum(len(item.data) for item in files)
    if total > MAX_TOTAL_BYTES:
        errors.append(Finding("skill_too_large", f"A skill is at most {MAX_TOTAL_BYTES} bytes in total."))


def body_findings(body: str, errors: list[Finding], layer: SkillLayer = DEFAULT_LAYER) -> str:
    cleaned = body.strip("\n")
    limit = MAX_FORMAT_BODY_CHARACTERS if layer is SkillLayer.FORMAT else MAX_BODY_CHARACTERS
    if not cleaned.strip():
        errors.append(Finding("body_empty", "SKILL.md needs instructions after the frontmatter."))
    if len(cleaned) > limit:
        errors.append(Finding("body_too_long", f"The body is longer than {limit} characters."))
    if has_control_characters(cleaned):
        errors.append(Finding("body_invalid", "The body contains control characters."))
    return cleaned + "\n"


def checksum_of(document: Mapping[str, Any], body: str, files: Sequence[ValidatedFile]) -> bytes:
    canonical = json.dumps(
        {
            "frontmatter": document,
            "body": body,
            "files": sorted((item.path, item.sha256.hex()) for item in files),
        },
        sort_keys=True,
        ensure_ascii=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).digest()


def validate_skill(skill_md: bytes, files: Sequence[SkillFileData]) -> ValidationOutcome:
    errors: list[Finding] = []
    warnings: list[Finding] = []
    totals_findings(len(skill_md), files, errors)
    text = decode_text(skill_md.removeprefix(b"\xef\xbb\xbf"))
    if text is None:
        errors.append(Finding("skill_md_invalid", "SKILL.md must be UTF-8 text.", SKILL_FILE_NAME))
        return ValidationOutcome(tuple(errors), tuple(warnings))
    parts = split_skill_md(normalize_text(text))
    if parts is None:
        errors.append(
            Finding("frontmatter_missing", "SKILL.md must start with a --- frontmatter block.", SKILL_FILE_NAME)
        )
        return ValidationOutcome(tuple(errors), tuple(warnings))
    raw = load_frontmatter(parts[0])
    if isinstance(raw, Finding):
        errors.append(raw)
        return ValidationOutcome(tuple(errors), tuple(warnings))
    fields = read_fields(raw, errors, warnings)
    body = body_findings(parts[1], errors, fields.layer)
    validated = file_findings(files, errors, warnings)
    if errors:
        return ValidationOutcome(tuple(errors), tuple(warnings))
    document = frontmatter_document(fields)
    skill = ParsedSkill(
        name=fields.name,
        description=fields.description,
        layer=fields.layer,
        license=fields.license,
        tokens=fields.tokens,
        body=body,
        frontmatter=document,
        files=tuple(sorted(validated, key=lambda item: item.path)),
        checksum=checksum_of(document, body, validated),
    )
    return ValidationOutcome((), tuple(warnings), skill)
