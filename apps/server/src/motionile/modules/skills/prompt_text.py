from collections.abc import Iterable, Sequence
from typing import Final

from motionile.modules.skills.user_domain import LOAD_CHARACTER_CAP, PROMPT_KINDS, FileKind

FILE_ORDER: Final = (FileKind.MARKDOWN, FileKind.JSON, FileKind.CSS, FileKind.JAVASCRIPT)


def reference_rank(kind: FileKind, path: str) -> tuple[int, str]:
    return FILE_ORDER.index(kind), path


def is_prompt_kind(kind: FileKind) -> bool:
    return kind in PROMPT_KINDS


def assemble_text(body: str, files: Iterable[tuple[str, str]]) -> str:
    parts = [body.rstrip("\n")]
    used = len(parts[0])
    for path, text in files:
        section = f"\n\n## Reference file {path}\n\n{text.strip(chr(10))}"
        if used + len(section) > LOAD_CHARACTER_CAP:
            continue
        parts.append(section)
        used += len(section)
    return "".join(parts) + "\n"


def ordered_references(items: Sequence[tuple[str, FileKind, str]]) -> list[tuple[str, str]]:
    prompt_items = [item for item in items if is_prompt_kind(item[1])]
    prompt_items.sort(key=lambda item: reference_rank(item[1], item[0]))
    return [(path, text) for path, _, text in prompt_items]
