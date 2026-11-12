from datetime import date

import pytest
from tests.unit.modules.generation.support import Harness

from motionile.engine.ai.formats import EventFields, ProductFields
from motionile.engine.ai.ports import SkillLayer
from motionile.engine.provenance import AiDisclosure
from motionile.modules.brand import BrandProfileNotFoundError
from motionile.modules.generation import JobStatus, PinnedSkillsUnfitError
from motionile.modules.generation.charging import CompletionFacts
from motionile.modules.generation.exceptions import (
    FormatDurationNotAllowedError,
    FormatFieldsInvalidError,
    FormatUnavailableError,
)
from motionile.modules.generation.repository import SceneMediaRow
from motionile.modules.generation.schemas import EstimateRequest, JobCreateRequest, JobOptionsRequest, SkillTryRequest

BRAND_ID = "0199eb00-0000-7000-8000-000000000999"
PRODUCT = ProductFields(kind="product", product_name="Lumen", key_features=["Fast"], cta_text="Try it today")


def product_request(**options: object) -> JobCreateRequest:
    return JobCreateRequest.model_validate(
        {"query": "Show Lumen", "options": {"durationSeconds": 30, "videoType": "product-demo", **options}}
    )


def enable_generation(harness: Harness) -> None:
    harness.reader.values["media.generation_enabled"] = True


async def test_a_default_job_is_an_explainer_with_automatic_media_and_no_brand(harness: Harness) -> None:
    await harness.fund(500)

    view = await harness.service.create(harness.session, harness.user_id, harness.request(), harness.key())

    assert (view.video_type, view.options.media, view.brand_profile_id) == ("educational-explainer", "auto", None)
    assert view.options.generated_images_reserved == 0
    assert (view.ai_disclosure, view.hold) == (None, None)


async def test_the_estimate_reserves_generated_images_up_to_the_format_and_platform_caps(harness: Harness) -> None:
    await harness.fund(500)
    enable_generation(harness)
    plain = await harness.service.estimate(
        harness.session, harness.user_id, EstimateRequest(options=JobOptionsRequest(duration_seconds=60, media="none"))
    )

    estimate = await harness.service.estimate(
        harness.session, harness.user_id, EstimateRequest(options=JobOptionsRequest(duration_seconds=60))
    )

    assert (estimate.generated_images_reserved, estimate.media_credits) == (4, 20)
    assert estimate.credits == plain.credits + 20
    assert estimate.parameters.generated_image_credits == 5
    assert (plain.generated_images_reserved, plain.media_credits) == (0, 0)


async def test_the_platform_cap_on_generated_images_wins_over_the_format_cap(harness: Harness) -> None:
    enable_generation(harness)
    harness.reader.values["media.max_generated_images_per_job"] = 2

    estimate = await harness.service.estimate(
        harness.session, harness.user_id, EstimateRequest(options=JobOptionsRequest(duration_seconds=60))
    )

    assert estimate.generated_images_reserved == 2


@pytest.mark.parametrize("media", ["stock_only", "none"])
async def test_stock_only_and_no_media_reserve_no_generated_images(harness: Harness, media: str) -> None:
    enable_generation(harness)

    estimate = await harness.service.estimate(
        harness.session,
        harness.user_id,
        EstimateRequest(options=JobOptionsRequest.model_validate({"durationSeconds": 60, "media": media})),
    )

    assert (estimate.media, estimate.generated_images_reserved, estimate.media_credits) == (media, 0, 0)


async def test_a_disabled_media_switch_reserves_nothing(harness: Harness) -> None:
    enable_generation(harness)
    harness.reader.values["media.enabled"] = False

    estimate = await harness.service.estimate(
        harness.session, harness.user_id, EstimateRequest(options=JobOptionsRequest(duration_seconds=60))
    )

    assert estimate.generated_images_reserved == 0


async def test_a_product_type_stores_its_fields(harness: Harness) -> None:
    await harness.fund(500)

    view = await harness.service.create(
        harness.session,
        harness.user_id,
        product_request(format_fields=PRODUCT),
        harness.key(),
    )

    assert view.video_type == "product-demo"
    assert view.options.format_fields == PRODUCT


async def test_a_product_type_without_fields_is_refused(harness: Harness) -> None:
    await harness.fund(500)

    with pytest.raises(FormatFieldsInvalidError) as raised:
        await harness.service.create(harness.session, harness.user_id, product_request(), "k")

    assert [error.type for error in raised.value.errors] == ["format_fields_required"]
    assert harness.world.jobs == {}


async def test_fields_on_a_type_without_fields_are_refused(harness: Harness) -> None:
    with pytest.raises(FormatFieldsInvalidError) as raised:
        await harness.service.estimate(
            harness.session,
            harness.user_id,
            EstimateRequest(options=JobOptionsRequest(duration_seconds=60, format_fields=PRODUCT)),
        )

    assert [error.type for error in raised.value.errors] == ["format_fields_not_allowed"]


async def test_an_event_in_the_past_is_refused(harness: Harness) -> None:
    past = EventFields(kind="event", title="Launch", date=date(2026, 1, 1), timezone="Asia/Kolkata", place="Online")

    with pytest.raises(FormatFieldsInvalidError) as raised:
        await harness.service.estimate(
            harness.session,
            harness.user_id,
            EstimateRequest(
                options=JobOptionsRequest(duration_seconds=15, video_type="event-invite", format_fields=past)
            ),
        )

    assert [error.type for error in raised.value.errors] == ["event_in_past"]


async def test_a_duration_outside_the_type_range_is_refused(harness: Harness) -> None:
    with pytest.raises(FormatDurationNotAllowedError) as raised:
        await harness.service.estimate(
            harness.session,
            harness.user_id,
            EstimateRequest(
                options=JobOptionsRequest(duration_seconds=60, video_type="promo-ad", format_fields=PRODUCT)
            ),
        )

    assert raised.value.extensions == {"videoType": "promo-ad", "minSeconds": 15, "maxSeconds": 30}


async def test_an_unknown_or_disabled_type_is_unavailable(harness: Harness) -> None:
    harness.formats.served_everything = False

    for video_type in ("tips-listicle", "not-a-format"):
        with pytest.raises(FormatUnavailableError):
            await harness.service.estimate(
                harness.session,
                harness.user_id,
                EstimateRequest(options=JobOptionsRequest(duration_seconds=30, video_type=video_type)),
            )


async def test_the_default_type_survives_an_unseeded_catalog(harness: Harness) -> None:
    harness.formats.served_everything = False

    estimate = await harness.service.estimate(
        harness.session, harness.user_id, EstimateRequest(options=JobOptionsRequest(duration_seconds=60))
    )

    assert estimate.video_type == "educational-explainer"


async def test_a_pinned_user_format_sets_the_video_type_from_its_base(harness: Harness) -> None:
    pin = harness.pins.add(harness.user_id, "my-tips", SkillLayer.FORMAT)
    harness.formats.bases[pin] = "tips-listicle"

    estimate = await harness.service.estimate(
        harness.session,
        harness.user_id,
        EstimateRequest(options=JobOptionsRequest(duration_seconds=30, pinned_skill_ids=[pin])),
    )

    assert estimate.video_type == "tips-listicle"


async def test_a_pinned_user_format_must_match_the_requested_type(harness: Harness) -> None:
    pin = harness.pins.add(harness.user_id, "my-tips", SkillLayer.FORMAT)
    harness.formats.bases[pin] = "tips-listicle"

    with pytest.raises(PinnedSkillsUnfitError) as raised:
        await harness.service.estimate(
            harness.session,
            harness.user_id,
            EstimateRequest(
                options=JobOptionsRequest(duration_seconds=60, pinned_skill_ids=[pin], video_type="tutorial-how-to")
            ),
        )

    assert raised.value.reason == "pin_format_conflict"


async def test_a_pinned_user_format_without_a_base_is_unfit(harness: Harness) -> None:
    pin = harness.pins.add(harness.user_id, "my-format", SkillLayer.FORMAT)

    with pytest.raises(PinnedSkillsUnfitError) as raised:
        await harness.service.estimate(
            harness.session,
            harness.user_id,
            EstimateRequest(options=JobOptionsRequest(duration_seconds=60, pinned_skill_ids=[pin])),
        )

    assert raised.value.reason == "pin_format_conflict"


async def test_the_default_brand_is_applied_and_written_to_the_job(harness: Harness) -> None:
    await harness.fund(500)
    profile = harness.brands.add(harness.user_id, default=True)

    view = await harness.service.create(harness.session, harness.user_id, harness.request(), harness.key())

    assert (view.brand_profile_id, view.options.brand_profile_id) == (profile, profile)
    assert harness.world.jobs[view.id].brand_profile_id == profile


async def test_a_user_can_opt_out_of_the_default_brand(harness: Harness) -> None:
    harness.brands.add(harness.user_id, default=True)

    estimate = await harness.service.estimate(
        harness.session,
        harness.user_id,
        EstimateRequest(options=JobOptionsRequest(duration_seconds=60, use_brand=False)),
    )

    assert estimate.brand_profile_id is None


async def test_an_explicit_brand_must_belong_to_the_user(harness: Harness) -> None:
    mine = harness.brands.add(harness.user_id)
    theirs = harness.brands.add(harness.other_id)

    estimate = await harness.service.estimate(
        harness.session,
        harness.user_id,
        EstimateRequest(options=JobOptionsRequest(duration_seconds=60, brand_profile_id=mine)),
    )
    assert estimate.brand_profile_id == mine
    with pytest.raises(BrandProfileNotFoundError):
        await harness.service.estimate(
            harness.session,
            harness.user_id,
            EstimateRequest(options=JobOptionsRequest(duration_seconds=60, brand_profile_id=theirs)),
        )


def test_a_brand_id_with_the_brand_turned_off_is_a_validation_error() -> None:
    with pytest.raises(ValueError, match="brandProfileId requires useBrand"):
        JobOptionsRequest.model_validate({"durationSeconds": 60, "useBrand": False, "brandProfileId": BRAND_ID})


async def test_a_preview_gets_no_brand_and_no_media(harness: Harness) -> None:
    harness.brands.add(harness.user_id, default=True)
    enable_generation(harness)
    pin = harness.pins.add(harness.user_id, "my-style", SkillLayer.VISUAL)
    await harness.fund(500)

    view = await harness.service.try_skill(
        harness.session, harness.user_id, pin, SkillTryRequest(query="How does TCP work?"), harness.key()
    )

    assert (view.options.media, view.options.generated_images_reserved, view.brand_profile_id) == ("none", 0, None)


async def test_completion_charges_generated_images_within_the_reservation_and_stores_the_disclosure(
    harness: Harness,
) -> None:
    await harness.fund(500)
    enable_generation(harness)
    view = await harness.service.create(harness.session, harness.user_id, harness.request(), harness.key())
    job = harness.world.jobs[view.id]
    job.status = JobStatus.RENDERING.value
    without_media = view.credits_reserved - 20

    charged = await harness.service.complete_job(
        harness.session,
        job.id,
        60_000,
        outcome=CompletionFacts(generated_images=2, ai_disclosure=AiDisclosure.REALISTIC_SYNTHETIC),
    )

    assert charged == without_media + 10
    assert job.ai_disclosure == "realistic_synthetic"


async def test_more_generated_images_than_reserved_are_never_charged(harness: Harness) -> None:
    await harness.fund(500)
    enable_generation(harness)
    view = await harness.service.create(harness.session, harness.user_id, harness.request(), harness.key())
    job = harness.world.jobs[view.id]
    job.status = JobStatus.RENDERING.value

    charged = await harness.service.complete_job(
        harness.session, job.id, 60_000, outcome=CompletionFacts(generated_images=9)
    )

    assert charged == view.credits_reserved


async def test_brand_seconds_are_not_charged(harness: Harness) -> None:
    await harness.fund(500)
    first = await harness.service.create(harness.session, harness.user_id, harness.request(), harness.key())
    second = await harness.service.create(harness.session, harness.user_id, harness.request(), harness.key())
    for view in (first, second):
        harness.world.jobs[view.id].status = JobStatus.RENDERING.value

    plain = await harness.service.complete_job(harness.session, first.id, 50_000)
    branded = await harness.service.complete_job(
        harness.session, second.id, 55_000, outcome=CompletionFacts(brand_ms=5_000)
    )

    assert branded == plain


async def test_a_completed_job_without_a_stored_disclosure_reads_as_ai_assisted(harness: Harness) -> None:
    job = harness.world.add_job(harness.user_id, status="completed")

    view = await harness.service.get(harness.session, harness.user_id, job.id)

    assert view.ai_disclosure is AiDisclosure.AI_ASSISTED


async def test_the_detail_view_summarises_the_scene_media(harness: Harness) -> None:
    job = harness.world.add_job(harness.user_id, status="completed")
    harness.world.media[job.id] = [
        SceneMediaRow("scene-0", "hero", "photo", "ready", "stock", None),
        SceneMediaRow("scene-1", "bg", "background", "ready", "generated", None),
        SceneMediaRow("scene-2", "icon", "icon", "fallback", None, "likeness_refused"),
    ]

    view = await harness.service.get(harness.session, harness.user_id, job.id)

    summary = view.media_summary
    assert summary is not None
    assert (summary.requested, summary.ready, summary.fallback) == (3, 2, 1)
    assert (summary.generated, summary.stock, summary.uploaded) == (1, 1, 0)
    assert summary.items[2].failure_code == "likeness_refused"
    assert await harness.world.factory(harness.session).scene_media(harness.other_id, job.id) == []
