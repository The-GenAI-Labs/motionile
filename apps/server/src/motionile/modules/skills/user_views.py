from collections.abc import Mapping, Sequence
from typing import Any

from motionile.engine.ai.formats import format_base_of
from motionile.engine.ai.ports import SkillLayer
from motionile.modules.skills.domain import checksum_prefix
from motionile.modules.skills.user_domain import ScanStatus, SkillStatus
from motionile.modules.skills.user_repository import FlaggedRow, StoredFile, UserSkillRecord, VersionRow
from motionile.modules.skills.user_schemas import (
    FileView,
    FindingView,
    FlaggedVersionView,
    ReasonView,
    UserSkillDetailView,
    UserSkillVersionDetailView,
    UserSkillVersionView,
    UserSkillView,
)
from motionile.modules.skills.validator import Finding


def finding_view(finding: Finding) -> FindingView:
    return FindingView(code=finding.code, message=finding.message, path=finding.path)


def reason_views(report: Mapping[str, Any] | None, key: str) -> list[ReasonView]:
    if report is None:
        return []
    items: Sequence[Mapping[str, Any]] = report.get(key, [])
    return [ReasonView(code=str(item["code"]), source=str(item["source"]), path=item.get("path")) for item in items]


def stored_findings(items: Sequence[Mapping[str, Any]]) -> list[FindingView]:
    return [FindingView(code=str(item["code"]), message=str(item["message"]), path=item.get("path")) for item in items]


def version_view(row: VersionRow, current_version_id: object) -> UserSkillVersionView:
    return UserSkillVersionView(
        version=row.version,
        scan_status=ScanStatus(row.scan_status),
        layer=SkillLayer(row.layer),
        checksum=checksum_prefix(row.checksum),
        created_at=row.created_at,
        scanned_at=row.scanned_at,
        activated_at=row.activated_at,
        is_current=row.id == current_version_id,
        overridden=row.override_reason is not None,
        reasons=reason_views(row.scan_report, "reasons"),
        scan_warnings=reason_views(row.scan_report, "warnings"),
        warnings=stored_findings(row.warnings),
    )


def file_view(item: StoredFile) -> FileView:
    return FileView(
        path=item.path, content_type=item.content_type, size_bytes=item.size_bytes, sha256=item.sha256.hex()
    )


def version_detail(
    row: VersionRow, current_version_id: object, files: Sequence[StoredFile]
) -> UserSkillVersionDetailView:
    metadata = row.frontmatter.get("metadata", {})
    return UserSkillVersionDetailView(
        **version_view(row, current_version_id).model_dump(),
        name=str(row.frontmatter["name"]),
        description=str(row.frontmatter["description"]),
        license=row.frontmatter.get("license"),
        tokens=metadata.get("tokens"),
        body=row.body,
        files=[file_view(item) for item in files],
        override_reason=row.override_reason,
        format_base=format_base_of(row.frontmatter) if row.layer == SkillLayer.FORMAT.value else None,
    )


def skill_view(record: UserSkillRecord) -> UserSkillView:
    return UserSkillView(
        id=record.id,
        slug=record.slug,
        name=record.name,
        description=record.description,
        layer=SkillLayer(record.layer),
        enabled=record.is_enabled,
        status=SkillStatus(record.status),
        current_version=record.current_version,
        latest_version=record.latest_version,
        latest_scan_status=ScanStatus(record.latest_scan_status),
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def skill_detail(record: UserSkillRecord, versions: Sequence[VersionRow]) -> UserSkillDetailView:
    return UserSkillDetailView(
        **skill_view(record).model_dump(),
        versions=[version_view(row, record.current_version_id) for row in versions],
    )


def flagged_view(row: FlaggedRow) -> FlaggedVersionView:
    return FlaggedVersionView(
        version_id=row.version_id,
        skill_id=row.skill_id,
        owner_user_id=row.owner_user_id,
        slug=row.slug,
        version=row.version,
        layer=SkillLayer(row.layer),
        created_at=row.created_at,
        scanned_at=row.scanned_at,
        reasons=reason_views(row.report, "reasons"),
        body=row.body,
    )
