from tests.integration.skills.support import SkillsApi

from motionile.core.clock import SystemClock
from motionile.engine.ai.formats import FORMAT_SLUGS
from motionile.engine.ai.llm.embeddings import FakeEmbedder
from motionile.engine.ai.skills.loader import load_library
from motionile.modules.skills import DatabaseSkillCatalog, SkillSeeder
from motionile.modules.skills.repository import SqlSkillRepository

FORMATS = "/v1/formats"


async def seed(skills_api: SkillsApi) -> None:
    seeder = SkillSeeder(skills_api.database.transaction, FakeEmbedder(), SystemClock(), SqlSkillRepository)
    await seeder.sync(load_library())


async def test_the_seeded_formats_are_listed_in_order_with_their_specs(skills_api: SkillsApi) -> None:
    await seed(skills_api)

    response = await skills_api.curator.get(FORMATS)

    assert response.status_code == 200
    assert response.headers["cache-control"] == "public, max-age=300"
    body = response.json()
    assert [item["slug"] for item in body["items"]] == list(FORMAT_SLUGS)
    assert body["defaultVideoType"] == "educational-explainer"
    promo = next(item for item in body["items"] if item["slug"] == "promo-ad")
    assert promo["durationPresetsS"] == [15, 20, 30]
    assert promo["fieldsKind"] == "product"
    assert "body" not in promo


async def test_a_disabled_format_disappears_from_the_listing_and_the_catalog(skills_api: SkillsApi) -> None:
    await seed(skills_api)
    await skills_api.execute("UPDATE skills SET is_enabled = false WHERE slug = 'quote-card'")

    body = (await skills_api.curator.get(FORMATS)).json()
    served = await DatabaseSkillCatalog(skills_api.database.transaction).by_slugs(["quote-card", "promo-ad"])

    assert "quote-card" not in [item["slug"] for item in body["items"]]
    assert [summary.slug for summary in served] == ["promo-ad"]


async def test_format_skills_are_seeded_with_their_layer_and_format_metadata(skills_api: SkillsApi) -> None:
    await seed(skills_api)

    rows = await skills_api.rows(
        "SELECT s.slug, v.layer, v.frontmatter -> 'metadata' -> 'format' ->> 'fields_kind' "
        "FROM skills s JOIN skill_versions v ON v.id = s.current_version_id "
        "WHERE v.layer = 'format' ORDER BY s.slug"
    )

    assert [row[0] for row in rows] == sorted(FORMAT_SLUGS)
    assert {row[1] for row in rows} == {"format"}
    assert {row[0]: row[2] for row in rows}["data-story"] == "data_table"
