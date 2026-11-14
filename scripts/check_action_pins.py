#!/usr/bin/env python3
import argparse
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_WORKFLOW_ROOT = REPOSITORY_ROOT / ".github"
USES_PATTERN = re.compile(r"^\s*-?\s*uses:\s*(?P<reference>\S+)\s*$")
PINNED_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+@[0-9a-f]{40}$")
DOCKER_DIGEST_PATTERN = re.compile(r"^docker://[^@\s]+@sha256:[0-9a-f]{64}$")


@dataclass(frozen=True)
class UnpinnedAction:
    path: Path
    line: int
    reference: str

    def describe(self, root: Path) -> str:
        try:
            shown = self.path.relative_to(root)
        except ValueError:
            shown = self.path
        return f"{shown}:{self.line}: {self.reference} is not pinned to a full commit SHA"


def workflow_files(root: Path) -> Iterator[Path]:
    for pattern in ("*.yml", "*.yaml"):
        yield from sorted(root.rglob(pattern))


def is_pinned(reference: str) -> bool:
    if reference.startswith("./"):
        return True
    return bool(PINNED_PATTERN.fullmatch(reference) or DOCKER_DIGEST_PATTERN.fullmatch(reference))


def unpinned_actions(root: Path) -> list[UnpinnedAction]:
    found: list[UnpinnedAction] = []
    for path in workflow_files(root):
        for number, text in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            match = USES_PATTERN.match(text)
            if match is None:
                continue
            reference = match.group("reference").strip("'\"")
            if not is_pinned(reference):
                found.append(UnpinnedAction(path=path, line=number, reference=reference))
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fail when a GitHub Actions step is not pinned to a commit SHA.")
    parser.add_argument("root", nargs="?", type=Path, default=DEFAULT_WORKFLOW_ROOT)
    arguments = parser.parse_args(argv)
    root: Path = arguments.root
    violations = unpinned_actions(root)
    for violation in violations:
        print(violation.describe(REPOSITORY_ROOT), file=sys.stderr)
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
