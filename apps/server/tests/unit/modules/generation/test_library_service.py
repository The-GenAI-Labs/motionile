from collections.abc import Collection
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.generation import GenerationWorld

from motionile.core.ids import new_id
from motionile.core.pagination import Cursor
from motionile.modules.generation.library_repository import LibraryFilter, LibraryRow
from motionile.modules.generation.library_schemas import LibraryItem
from motionile.modules.generation.library_service import LibraryService
from motionile.modules.media import Aspect, ContentCredentialsView, MediaCreditView, RenditionStatus, RenditionView

STOCK_CREDIT = MediaCreditView(
    provider="pixabay",
    generated=False,
    author_name="Lin",
    author_url="https://pixabay.com/users/lin-1/",
    page_url="https://pixabay.com/photos/sea-2/",
    license_name="Pixabay Content License",
    license_url="https://pixabay.com/service/license-summary/",
)
GENERATED_CREDIT = MediaCreditView(
    provider="bfl",
    generated=True,
    author_name=None,
    author_url=None,
    page_url=None,
    license_name=None,
    license_url=None,
)


class FakeMedia:
    def __init__(self) -> None:
        self.asked: list[tuple[UUID, UUID]] = []

    async def renditions_for(self, session: AsyncSession, user_id: UUID, render_id: UUID) -> list[RenditionView]:
        del session
        self.asked.append((user_id, render_id))
        return [
            RenditionView(
                id=new_id(),
                aspect=Aspect.LANDSCAPE,
                width=1920,
                height=1080,
                duration_ms=30_000,
                status=RenditionStatus.READY,
                burned_in_subtitles=False,
                content_credentials=ContentCredentialsView(status="verified", trust="trusted"),
            )
        ]


class FakeCredits:
    def __init__(self) -> None:
        self.credits: dict[tuple[UUID, UUID], list[MediaCreditView]] = {}
        self.asked: list[tuple[UUID, UUID]] = []

    async def media_credits(self, session: AsyncSession, user_id: UUID, job_id: UUID) -> list[MediaCreditView]:
        del session
        self.asked.append((user_id, job_id))
        return self.credits.get((user_id, job_id), [])


@dataclass
class FakeLibraryStore:
    rows: list[LibraryRow] = field(default_factory=list[LibraryRow])

    async def page(
        self, user_id: UUID, library_filter: LibraryFilter, cursor: Cursor | None, limit: int
    ) -> list[LibraryRow]:
        del library_filter, cursor
        return [row for row in self.rows if row.job.user_id == user_id][: limit + 1]

    async def fallback_scene_keys(self, job_ids: Collection[UUID]) -> dict[UUID, list[str]]:
        return {job_id: [] for job_id in job_ids}


class Fixture:
    def __init__(self) -> None:
        self.session = AsyncSession()
        self.world = GenerationWorld()
        self.owner = new_id()
        self.media = FakeMedia()
        self.credits = FakeCredits()
        self.store = FakeLibraryStore()
        self.service = LibraryService(self.media, self.credits, store_factory=lambda _session: self.store)

    def add(self, disclosure: str | None) -> UUID:
        job = self.world.add_job(self.owner, status="completed", render_id=new_id(), ai_disclosure=disclosure)
        self.store.rows.append(LibraryRow(job, "Title", None))
        return job.id

    async def items(self) -> list[LibraryItem]:
        return (await self.service.page(self.session, self.owner, LibraryFilter(), None, 10)).items


async def test_items_carry_the_disclosure_with_a_legacy_null_read_as_ai_assisted() -> None:
    fixture = Fixture()
    legacy = fixture.add(None)
    realistic = fixture.add("realistic_synthetic")

    items = {item.job_id: item for item in await fixture.items()}

    assert items[legacy].ai_disclosure == "ai_assisted"
    assert items[realistic].ai_disclosure == "realistic_synthetic"


async def test_items_carry_the_media_credits_of_their_own_job_for_the_owner() -> None:
    fixture = Fixture()
    credited = fixture.add(None)
    plain = fixture.add(None)
    fixture.credits.credits[(fixture.owner, credited)] = [STOCK_CREDIT, GENERATED_CREDIT]

    items = {item.job_id: item for item in await fixture.items()}

    assert items[credited].media_credits == [STOCK_CREDIT, GENERATED_CREDIT]
    assert items[plain].media_credits == []
    assert sorted(fixture.credits.asked) == sorted([(fixture.owner, credited), (fixture.owner, plain)])


async def test_the_wire_shape_is_camel_case_and_holds_no_storage_details() -> None:
    fixture = Fixture()
    job_id = fixture.add("ai_assisted")
    fixture.credits.credits[(fixture.owner, job_id)] = [GENERATED_CREDIT]

    wire = (await fixture.items())[0].model_dump(mode="json", by_alias=True)

    assert wire["aiDisclosure"] == "ai_assisted"
    assert wire["mediaCredits"] == [
        {
            "provider": "bfl",
            "generated": True,
            "authorName": None,
            "authorUrl": None,
            "pageUrl": None,
            "licenseName": None,
            "licenseUrl": None,
        }
    ]
