import json
from typing import Any
from uuid import UUID

from tests.fakes.studio import StudioHarness, chunks_of

from motionile.core.ids import new_id
from motionile.modules.media import studio_transcript_key
from motionile.modules.studio.domain import AssetSource, AssetStatus, TranscriptStatus
from motionile.modules.studio.models import StudioAsset
from motionile.modules.studio.schemas import ProjectCreateRequest, ProjectView, RevisionCreateRequest

USER = UUID("01939a5e-0000-7000-8000-0000000000b1")
OTHER = UUID("01939a5e-0000-7000-8000-0000000000b2")


async def new_project(harness: StudioHarness, user_id: UUID = USER, name: str = "Launch film") -> ProjectView:
    return await harness.service.create_project(user_id, ProjectCreateRequest(name=name))


async def ready_asset(  # noqa: PLR0913
    harness: StudioHarness,
    project_id: UUID,
    *,
    user_id: UUID = USER,
    kind: str = "video",
    duration_ms: int = 10_000,
    words: list[list[Any]] | None = None,
    disclosure: str | None = None,
) -> StudioAsset:
    asset = StudioAsset(
        id=new_id(),
        project_id=project_id,
        user_id=user_id,
        source=AssetSource.UPLOAD.value if disclosure is None else AssetSource.MOTIONILE_JOB.value,
        source_aspect=None if disclosure is None else "16:9",
        kind=kind,
        status=AssetStatus.READY.value,
        label="clip.mp4",
        original_extension="mp4",
        original_size_bytes=1000,
        duration_ms=duration_ms,
        width=1280 if kind == "video" else None,
        height=720 if kind == "video" else None,
        has_audio=True,
        proxy_extension="mp4" if kind == "video" else "m4a",
        thumbnail_count=10 if kind == "video" else 0,
        transcript_status=(TranscriptStatus.READY if words is not None else TranscriptStatus.UNAVAILABLE).value,
        ai_disclosure=disclosure,
    )
    async with harness.world.transaction() as session:
        await harness.world.store(session).add(asset)
    if words is not None:
        payload = json.dumps({"version": 1, "words": words}).encode()
        await harness.storage.put(
            studio_transcript_key(user_id, project_id, asset.id), chunks_of(payload), content_type="application/json"
        )
    return asset


def add_clip_request(
    project: ProjectView, asset_id: UUID, *, start: int = 0, duration: int = 3000
) -> RevisionCreateRequest:
    return RevisionCreateRequest.model_validate(
        {
            "baseVersion": project.version,
            "ops": [
                {
                    "op": "add_clip",
                    "trackId": project.document.tracks[0].id,
                    "clip": {"assetId": str(asset_id), "kind": "video", "startMs": start, "durationMs": duration},
                }
            ],
            "summary": "Added a clip",
        }
    )


def revision(base_version: int, *ops: dict[str, Any]) -> RevisionCreateRequest:
    return RevisionCreateRequest.model_validate({"baseVersion": base_version, "ops": list(ops)})
