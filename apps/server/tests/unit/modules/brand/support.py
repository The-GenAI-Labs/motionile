import io
from dataclasses import dataclass, field
from datetime import timedelta
from uuid import UUID

from PIL import Image, ImageDraw
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.brand import EPOCH, BrandWorld, FakeBrandSafety, StaticBrandRuntime
from tests.fakes.storage import InMemoryStorage

from motionile.core.clock import FrozenClock
from motionile.core.db import after_commit
from motionile.engine.audio.providers.fake import FakePronunciationDictionaries
from motionile.modules.brand.preview_state import PendingPreview, PreviewState
from motionile.modules.brand.pronunciation_sync import DictionaryTarget, PronunciationSyncer
from motionile.modules.brand.service import BrandService, BrandServiceDeps
from motionile.modules.media import AssetService

USER = UUID("0199eb00-0000-7000-8000-0000000000a1")
OTHER = UUID("0199eb00-0000-7000-8000-0000000000a2")
SYNC_MODEL = "eleven_multilingual_v2"


def logo_png(width: int = 240, height: int = 120) -> bytes:
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, width * 3 // 5, height - 1), fill=(230, 60, 40, 255))
    draw.rectangle((width * 3 // 5, 0, width - 1, height - 1), fill=(30, 90, 200, 255))
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


LOGO_SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">'
    b'<rect width="120" height="100" fill="#e63c28"/><rect x="120" width="80" height="100" fill="#1e5ac8"/></svg>'
)


@dataclass
class MemoryStates:
    states: dict[tuple[UUID, UUID], PreviewState] = field(default_factory=dict[tuple[UUID, UUID], PreviewState])
    pending: dict[UUID, PendingPreview] = field(default_factory=dict[UUID, PendingPreview])
    ttls: list[timedelta] = field(default_factory=list[timedelta])
    claim_ttls: list[timedelta] = field(default_factory=list[timedelta])

    async def load(self, user_id: UUID, profile_id: UUID) -> PreviewState | None:
        return self.states.get((user_id, profile_id))

    async def save(self, user_id: UUID, profile_id: UUID, state: PreviewState, ttl: timedelta) -> None:
        self.states[(user_id, profile_id)] = state
        self.ttls.append(ttl)

    async def delete(self, user_id: UUID, profile_id: UUID) -> None:
        self.states.pop((user_id, profile_id), None)
        holder = self.pending.get(user_id)
        if holder is not None and holder.profile_id == profile_id:
            del self.pending[user_id]

    async def claim(self, user_id: UUID, pending: PendingPreview, ttl: timedelta) -> bool:
        holder = self.pending.setdefault(user_id, pending)
        self.claim_ttls.append(ttl)
        return holder == pending

    async def release(self, user_id: UUID, preview_id: UUID) -> None:
        holder = self.pending.get(user_id)
        if holder is not None and holder.preview_id == preview_id:
            del self.pending[user_id]


@dataclass
class Harness:
    world: BrandWorld
    storage: InMemoryStorage
    safety: FakeBrandSafety
    runtime: StaticBrandRuntime
    clock: FrozenClock
    dictionaries: FakePronunciationDictionaries
    service: BrandService
    syncer: PronunciationSyncer
    states: MemoryStates
    syncs: list[tuple[UUID, UUID]] = field(default_factory=list[tuple[UUID, UUID]])
    archives: list[str] = field(default_factory=list[str])


def build_harness(*, image_uploads_enabled: bool = True, dictionaries_enabled: bool = True) -> Harness:
    world = BrandWorld()
    storage = InMemoryStorage()
    safety = FakeBrandSafety()
    runtime = StaticBrandRuntime()
    clock = FrozenClock(EPOCH)
    dictionaries = FakePronunciationDictionaries(provider="elevenlabs")
    target = DictionaryTarget(dictionaries, SYNC_MODEL) if dictionaries_enabled else None
    syncs: list[tuple[UUID, UUID]] = []
    archives: list[str] = []
    states = MemoryStates()

    def enqueue_sync(session: AsyncSession, user_id: UUID, profile_id: UUID) -> None:
        async def record() -> None:
            syncs.append((user_id, profile_id))

        after_commit(session, record)

    def enqueue_archive(session: AsyncSession, dictionary_id: str) -> None:
        async def record() -> None:
            archives.append(dictionary_id)

        after_commit(session, record)

    service = BrandService(
        BrandServiceDeps(
            transaction=world.transaction,
            profiles=world.profile_store,
            fonts=world.font_store,
            runtime=runtime,
            safety=safety.bind,
            assets=AssetService(storage, world.media.asset_store),
            storage=storage,
            clock=clock,
            enqueue_sync=enqueue_sync,
            enqueue_archive=enqueue_archive,
            logo_url_ttl=timedelta(minutes=15),
            image_uploads_enabled=image_uploads_enabled,
            preview_states=states,
            dictionary_target=target,
        )
    )
    syncer = PronunciationSyncer(world.transaction, world.profile_store, target, clock)
    return Harness(world, storage, safety, runtime, clock, dictionaries, service, syncer, states, syncs, archives)
