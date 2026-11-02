from typing import Any, Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.resources import Resources
from motionile.modules.media import user_skill_prefix
from motionile.modules.skills.user_repository import SqlUserSkillRepository, StoredFile, UserSkillRecord, VersionRow
from motionile.modules.users import export_registry, purge_registry

HOOK_NAME: Final = "skills"


def file_record(item: StoredFile) -> dict[str, Any]:
    return {
        "path": item.path,
        "content_type": item.content_type,
        "size_bytes": item.size_bytes,
        "sha256": item.sha256.hex(),
    }


def version_record(row: VersionRow, files: list[StoredFile]) -> dict[str, Any]:
    return {
        "version": row.version,
        "scan_status": row.scan_status,
        "layer": row.layer,
        "frontmatter": row.frontmatter,
        "body": row.body,
        "checksum": row.checksum.hex(),
        "override_reason": row.override_reason,
        "created_at": row.created_at.isoformat(),
        "scanned_at": row.scanned_at.isoformat() if row.scanned_at is not None else None,
        "activated_at": row.activated_at.isoformat() if row.activated_at is not None else None,
        "files": [file_record(item) for item in files],
    }


def skill_record(record: UserSkillRecord, versions: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "id": str(record.id),
        "slug": record.slug,
        "name": record.name,
        "description": record.description,
        "layer": record.layer,
        "enabled": record.is_enabled,
        "status": record.status,
        "current_version": record.current_version,
        "created_at": record.created_at.isoformat(),
        "updated_at": record.updated_at.isoformat(),
        "versions": versions,
    }


async def export_user_skills(session: AsyncSession, user_id: UUID) -> object:
    store = SqlUserSkillRepository(session)
    skills: list[dict[str, Any]] = []
    for record, versions in await store.export_rows(user_id):
        rendered = [version_record(row, await store.files_of(user_id, row.id)) for row in versions]
        skills.append(skill_record(record, rendered))
    return {"skills": skills}


async def purge_user_skills(resources: Resources, session: AsyncSession, user_id: UUID) -> None:
    del session
    await resources.storage.delete_prefix(user_skill_prefix(user_id))


def register_hooks() -> None:
    purge_registry.register(HOOK_NAME, purge_user_skills)
    export_registry.register(HOOK_NAME, export_user_skills)
