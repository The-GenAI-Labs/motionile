import json
from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import Final

from pydantic import JsonValue

from motionile.engine.ai.graphs.state import IssueRecord
from motionile.engine.ai.ports import CompositionIssue, SceneRecord
from motionile.engine.ai.scenes.models import ComposableModule, SceneBudgets, SceneModuleV2, StaticFinding
from motionile.engine.ai.scenes.static_checks import check_job_budget, check_scene_module, scene_weight
from motionile.engine.render.library_rules import load_library_rules
from motionile.engine.render.runtime.components import load_component_catalog

MAX_ISSUES_PER_SCENE: Final = 8
MAX_MESSAGE_CHARS: Final = 400
MAX_DETAIL_CHARS: Final = 300
MAX_EVENT_CODES: Final = 12
STATIC_KIND: Final = "static"


def clipped_detail(detail: dict[str, JsonValue]) -> dict[str, JsonValue]:
    return detail if len(json.dumps(detail, ensure_ascii=False)) <= MAX_DETAIL_CHARS else {}


def to_record(issue: CompositionIssue, scene_id: str) -> IssueRecord:
    return IssueRecord(
        scene_id=scene_id,
        code=issue.code,
        severity=issue.severity,
        kind=issue.kind,
        message=issue.message[:MAX_MESSAGE_CHARS],
        aspect=issue.aspect,
        time_ms=issue.time_ms,
        detail=clipped_detail(dict(issue.detail)),
    )


def to_issue(record: IssueRecord) -> CompositionIssue:
    return CompositionIssue(
        code=record["code"],
        severity=record["severity"],
        kind=record["kind"],
        message=record["message"],
        scene_id=record["scene_id"],
        aspect=record["aspect"],
        time_ms=record["time_ms"],
        detail=record["detail"],
    )


def static_issue(scene_id: str, finding: StaticFinding) -> CompositionIssue:
    detail: dict[str, JsonValue] = {}
    if finding.line is not None:
        detail["line"] = finding.line
    if finding.detail is not None:
        detail["detail"] = finding.detail
    return CompositionIssue(
        code=finding.code.value,
        severity="error",
        kind=STATIC_KIND,
        message=finding.message,
        scene_id=scene_id,
        detail=detail,
    )


def module_issues(
    module: ComposableModule,
    available_assets: Collection[str] = (),
    *,
    budgets: SceneBudgets | None = None,
    runtime_assets: Collection[str] | None = None,
) -> list[CompositionIssue]:
    findings = check_scene_module(
        module, available_assets=available_assets, budgets=budgets, runtime_assets=runtime_assets
    )
    return [static_issue(module.scene_id, finding) for finding in findings]


def heaviest_scene(modules: Sequence[ComposableModule]) -> str | None:
    candidates = [module for module in modules if isinstance(module, SceneModuleV2)]
    if not candidates:
        return None
    rules = load_library_rules()
    catalog = load_component_catalog()
    return max(candidates, key=lambda module: scene_weight(module, rules, catalog)).scene_id


def job_budget_issues(
    modules: Sequence[ComposableModule], budgets: SceneBudgets | None = None
) -> list[CompositionIssue]:
    target = heaviest_scene(modules)
    if target is None:
        return []
    return [static_issue(target, finding) for finding in check_job_budget(modules, budgets=budgets)]


def static_records(
    records: Iterable[SceneRecord],
    available_assets: Mapping[str, Collection[str]] | None = None,
    *,
    budgets: SceneBudgets | None = None,
    runtime_assets: Collection[str] | None = None,
) -> list[IssueRecord]:
    found: list[IssueRecord] = []
    assets = available_assets or {}
    checked: list[ComposableModule] = []
    for record in records:
        if record.module is None or record.is_fallback:
            continue
        checked.append(record.module)
        issues = module_issues(
            record.module, assets.get(record.scene_id, ()), budgets=budgets, runtime_assets=runtime_assets
        )
        found.extend(to_record(issue, record.scene_id) for issue in issues[:MAX_ISSUES_PER_SCENE])
    found.extend(to_record(issue, issue.scene_id or "") for issue in job_budget_issues(checked, budgets))
    return found


def attribute_issues(
    issues: Iterable[CompositionIssue], scene_ids: Collection[str], document_targets: Sequence[str]
) -> dict[str, list[CompositionIssue]]:
    grouped: dict[str, list[CompositionIssue]] = {}
    for issue in issues:
        scene_id = issue.scene_id
        targets = [scene_id] if scene_id is not None and scene_id in scene_ids else list(document_targets)
        for target in targets:
            grouped.setdefault(target, []).append(issue)
    return grouped


def blocking_records(grouped: dict[str, list[CompositionIssue]]) -> list[IssueRecord]:
    return [
        to_record(issue, scene_id)
        for scene_id, issues in grouped.items()
        for issue in [candidate for candidate in issues if candidate.is_blocking][:MAX_ISSUES_PER_SCENE]
    ]


def group_records(records: Iterable[IssueRecord]) -> dict[str, list[CompositionIssue]]:
    grouped: dict[str, list[CompositionIssue]] = {}
    for record in records:
        grouped.setdefault(record["scene_id"], []).append(to_issue(record))
    return grouped


def issue_codes(issues: Iterable[CompositionIssue]) -> list[JsonValue]:
    return list[JsonValue](sorted({issue.code for issue in issues})[:MAX_EVENT_CODES])


def issues_json(issues: Iterable[CompositionIssue]) -> str:
    entries: list[dict[str, JsonValue]] = []
    for issue in issues:
        entry: dict[str, JsonValue] = {
            "code": issue.code,
            "severity": issue.severity,
            "kind": issue.kind,
            "message": issue.message,
        }
        if issue.aspect is not None:
            entry["aspect"] = issue.aspect
        if issue.time_ms is not None:
            entry["timeMs"] = issue.time_ms
        if issue.detail:
            entry["details"] = dict(issue.detail)
        entries.append(entry)
    return json.dumps(entries, ensure_ascii=False, separators=(",", ":"))
