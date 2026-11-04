from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.db import after_commit
from motionile.core.ids import new_id
from motionile.core.resources import Resources
from motionile.core.storage.s3 import S3Storage
from motionile.modules.media import (
    Aspect,
    Asset,
    MediaService,
    Render,
    RenderOptions,
    RenderSource,
    Rendition,
    SceneScript,
    SynthesizeNarration,
)
from motionile.modules.media.builders import assets_for, delivery_for, render_commands_for
from motionile.modules.media.keys import poster_key, rendition_key
from motionile.modules.media.render_options import ResolvedVoice
from motionile.modules.publishing.media_gateway import MediaGateway

COMPOSITION = "<html><body><main id='stage'></main></body></html>"
VIDEO_BYTES = bytes(range(256)) * 400
POSTER_BYTES = b"\xff\xd8\xff" + bytes(512)
NOW = datetime(2026, 11, 2, 12, 0, tzinfo=UTC)
VOICE = ResolvedVoice(
    voice_id=UUID("018f0000-0000-7000-8000-0000000000aa"),
    provider="fake",
    provider_voice_id="fake-voice-aria",
    language="en",
)
SCENES = [SceneScript(scene_id="intro", text="How TCP opens a connection."), SceneScript(scene_id="end", text="Done.")]
WIDTHS = {Aspect.LANDSCAPE: (1920, 1080), Aspect.PORTRAIT: (1080, 1920), Aspect.SQUARE: (1080, 1080)}


@dataclass
class RenderDispatchRecorder:
    ids: list[UUID] = field(default_factory=list[UUID])

    def __call__(self, session: AsyncSession, render_id: UUID) -> None:
        async def record() -> None:
            self.ids.append(render_id)

        after_commit(session, record)


@dataclass
class RealMedia:
    service: MediaService
    gateway: MediaGateway
    storage: S3Storage
    dispatched: RenderDispatchRecorder
    resources: Resources

    async def create_source_render(self, owner: UUID, aspects: list[Aspect]) -> UUID:
        options = RenderOptions(
            aspects=aspects,
            fps=24,
            narration=SynthesizeNarration(mode="synthesize", voice=VOICE, scenes=SCENES),
        )
        async with self.resources.database.transaction() as session:
            view = await self.service.create_render(session, owner, COMPOSITION, options, RenderSource.JOB)
        await self.finish_render(owner, view.id, aspects)
        return view.id

    async def finish_render(self, owner: UUID, render_id: UUID, aspects: list[Aspect]) -> None:
        async with self.resources.database.transaction() as session:
            render = await session.get(Render, render_id)
            assert render is not None
            render.status = "completed"
            render.progress = 100
            render.duration_ms = 5_000
            render.started_at = NOW
            render.completed_at = NOW
            for aspect in aspects:
                video = asset(owner, rendition_key(owner, render_id, aspect), "video", "video/mp4", len(VIDEO_BYTES))
                poster = asset(
                    owner, poster_key(owner, render_id, aspect, "jpg"), "thumbnail", "image/jpeg", len(POSTER_BYTES)
                )
                session.add_all([video, poster])
                await session.flush()
                width, height = WIDTHS[aspect]
                session.add(
                    Rendition(
                        id=new_id(),
                        render_id=render_id,
                        aspect=aspect.value,
                        width=width,
                        height=height,
                        asset_id=video.id,
                        poster_jpeg_asset_id=poster.id,
                        status="ready",
                        duration_ms=5_000,
                    )
                )
        for aspect in aspects:
            await self.put(rendition_key(owner, render_id, aspect), VIDEO_BYTES, "video/mp4")
            await self.put(poster_key(owner, render_id, aspect, "jpg"), POSTER_BYTES, "image/jpeg")

    async def fail_render(self, render_id: UUID) -> None:
        async with self.resources.database.transaction() as session:
            await session.execute(
                text(
                    "UPDATE renders SET status = 'failed', error_code = 'render_failed', "
                    "error_message = 'the browser stopped', completed_at = now() WHERE id = :id"
                ),
                {"id": render_id},
            )

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        async def chunks() -> AsyncIterator[bytes]:
            yield data

        await self.storage.put(key, chunks(), content_type=content_type)


def asset(owner: UUID, key: str, kind: str, content_type: str, size: int) -> Asset:
    return Asset(
        id=new_id(),
        owner_user_id=owner,
        kind=kind,
        storage_key=key,
        content_type=content_type,
        size_bytes=size,
        sha256=bytes(32),
        status="ready",
        metadata_={},
    )


def build_real_media(resources: Resources) -> RealMedia:
    dispatched = RenderDispatchRecorder()
    service = MediaService(
        delivery_for(resources), commands=render_commands_for(resources, dispatched), assets=assets_for(resources)
    )
    storage = resources.storage
    assert isinstance(storage, S3Storage)
    return RealMedia(service, MediaGateway(service), storage, dispatched, resources)
