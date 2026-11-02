import json
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from httpx import AsyncClient, Response
from sqlalchemy import text
from tests.integration.generation_support import GenerationApi
from tests.integration.test_auth import csrf

from motionile.core.db import Database
from motionile.core.ids import new_id
from motionile.engine.ai.llm.embeddings import hashed_vector
from motionile.modules.memory.models import Memory
from motionile.modules.memory.repository import NewMemory, SqlMemoryRepository

SKILL_BODY = "Draw every diagram as a left to right flow. Style marker marker-gamma."
SOURCE_TEXT = (
    b"# DNS resolution\n\n"
    b"The Domain Name System maps names to addresses. A recursive resolver asks the root servers, "
    b"then the top level domain servers, then the authoritative servers. Resolvers cache answers "
    b"for the time to live that the authoritative server states.\n\n"
    b"## Caching\n\nCaching keeps repeated lookups fast and reduces the load on authoritative servers.\n"
)


@dataclass
class UserSkillSeed:
    skill_id: UUID
    version_id: UUID
    slug: str


async def seed_user_skill(  # noqa: PLR0913
    database: Database,
    owner: UUID,
    slug: str = "my-diagrams",
    *,
    layer: str = "visual",
    body: str = SKILL_BODY,
    scan_status: str = "passed",
    enabled: bool = True,
) -> UserSkillSeed:
    skill_id, version_id = new_id(), new_id()
    frontmatter = json.dumps(
        {"name": slug, "description": "Flow diagrams", "metadata": {"motionile": {"layer": layer}}}
    )
    async with database.transaction() as session:
        await session.execute(
            text(
                "INSERT INTO skills (id, owner_user_id, slug, name, description, layer, visibility, status, "
                "is_enabled) "
                "VALUES (:id, :owner, :slug, :name, 'Flow diagrams', :layer, 'private', 'active', :enabled)"
            ),
            {
                "id": skill_id,
                "owner": owner,
                "slug": slug,
                "name": slug.replace("-", " ").title(),
                "layer": layer,
                "enabled": enabled,
            },
        )
        await session.execute(
            text(
                "INSERT INTO skill_versions (id, skill_id, version, body_md, frontmatter, checksum, scan_status, "
                "scanned_at, layer, activated_at) VALUES (:id, :skill, 1, :body, CAST(:frontmatter AS jsonb), "
                ":checksum, :status, now(), :layer, now())"
            ),
            {
                "id": version_id,
                "skill": skill_id,
                "body": body,
                "frontmatter": frontmatter,
                "checksum": bytes(32),
                "status": scan_status,
                "layer": layer,
            },
        )
        await session.execute(
            text("UPDATE skills SET current_version_id = :version WHERE id = :id"),
            {"version": version_id, "id": skill_id},
        )
    return UserSkillSeed(skill_id, version_id, slug)


async def seed_memory(database: Database, owner: UUID, content: str, dimensions: int, model: str) -> Memory:
    async with database.transaction() as session:
        return await SqlMemoryRepository(session).insert(
            NewMemory(
                user_id=owner,
                kind="preference",
                content=content,
                status="active",
                source="user",
                source_ref=None,
                embedding=hashed_vector(content, dimensions),
                model=model,
            )
        )


async def post_json(client: AsyncClient, path: str, body: dict[str, Any], *, key: str | None = None) -> Response:
    headers = {**csrf(client), **({"Idempotency-Key": key} if key else {})}
    return await client.post(path, json=body, headers=headers)


def user_text_blocks(requests: list[Any], job_id: UUID, task: Any) -> str:
    chosen = [call for call in requests if call.task is task and call.context.job_id == job_id]
    return "\n".join(block for call in chosen for block in call.user_blocks if isinstance(block, str))


async def purge_context_data(api: GenerationApi) -> None:
    async with api.database.transaction() as session:
        await session.execute(text("SET LOCAL motionile.allow_purge = 'on'"))
        await session.execute(text("DELETE FROM job_feedback"))
        await session.execute(text("DELETE FROM memories"))
