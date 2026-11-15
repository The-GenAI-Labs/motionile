from pathlib import Path

import pytest

from scripts.check_action_pins import DEFAULT_WORKFLOW_ROOT, is_pinned, main, unpinned_actions

FIXTURES = Path(__file__).parent / "fixtures" / "action_pins"


@pytest.mark.parametrize(
    "reference",
    [
        "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
        "./.github/actions/setup",
        "./.github/workflows/_deploy.yml",
        "github/codeql-action/init@3d3c42e5aac5ba805825da76410c181273ba90b1",
    ],
)
def test_accepts_pinned_references(reference: str) -> None:
    assert is_pinned(reference)


@pytest.mark.parametrize(
    "reference",
    ["actions/checkout@v7.0.1", "actions/checkout@main", "actions/checkout@3d3c42e", "docker://alpine:3"],
)
def test_refuses_tags_branches_and_short_shas(reference: str) -> None:
    assert not is_pinned(reference)


def test_pinned_fixture_passes() -> None:
    assert unpinned_actions(FIXTURES / "pinned") == []
    assert main([str(FIXTURES / "pinned")]) == 0


def test_unpinned_fixture_reports_every_step() -> None:
    violations = unpinned_actions(FIXTURES / "unpinned")
    assert [violation.reference for violation in violations] == [
        "actions/checkout@v7.0.1",
        "actions/setup-node@main",
        "docker://alpine:3",
    ]
    assert main([str(FIXTURES / "unpinned")]) == 1


def test_repository_workflows_are_pinned() -> None:
    assert unpinned_actions(DEFAULT_WORKFLOW_ROOT) == []
