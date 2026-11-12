from dataclasses import replace

import pytest
from tests.fakes.safety_core import SafetyHarness
from tests.unit.modules.generation.support import Harness

from motionile.engine.ai.formats import ProductFields, fields_text
from motionile.engine.safety import SubjectType
from motionile.modules.generation import JobStatus
from motionile.modules.generation.byom_schemas import CreateQuoteRequest
from motionile.modules.generation.schemas import EstimateRequest, JobCreateRequest, JobOptionsRequest
from motionile.modules.generation.service import GenerationService
from motionile.modules.safety import ContentBlockedError

INJECTED = "mo-fake-injection:malicious"
HELD = "mo-fake-moderation:violence:600"


def product(name: str) -> ProductFields:
    return ProductFields(kind="product", product_name=name, key_features=["Fast sync"], cta_text="Try it today")


def options(name: str) -> JobOptionsRequest:
    return JobOptionsRequest.model_validate(
        {"durationSeconds": 30, "videoType": "product-demo", "formatFields": product(name)}
    )


class Screened:
    def __init__(self, harness: Harness) -> None:
        self.harness = harness
        self.safety = SafetyHarness()
        self.service = GenerationService(replace(harness.deps, safety=self.safety.service()))

    async def create(self, name: str, *, query: str = "Show Lumen") -> JobStatus:
        await self.harness.fund(500)
        request = JobCreateRequest(query=query, options=options(name))
        view = await self.service.create(self.harness.session, self.harness.user_id, request, self.harness.key())
        return view.status


@pytest.fixture
def screened(harness: Harness) -> Screened:
    return Screened(harness)


async def test_an_injected_product_name_is_refused_as_prompt_injection(screened: Screened) -> None:
    with pytest.raises(ContentBlockedError) as raised:
        await screened.create(f"Lumen {INJECTED}")

    assert raised.value.code == "policy_prompt_injection"
    assert screened.harness.world.jobs == {}
    assert screened.harness.wallet() == (500, 0)


async def test_a_product_name_under_review_holds_the_job(screened: Screened) -> None:
    status = await screened.create(f"Lumen {HELD}")

    assert status is JobStatus.HELD
    job = next(iter(screened.harness.world.jobs.values()))
    assert screened.harness.dispatch.runs == []
    assert screened.harness.world.events[-1].payload["reviewId"] is not None
    assert job.credits_reserved > 0


async def test_clean_fields_pass_and_run(screened: Screened) -> None:
    status = await screened.create("Lumen")

    assert status is JobStatus.QUEUED
    assert len(screened.harness.dispatch.runs) == 1


async def test_the_query_and_the_fields_are_screened_together_as_the_query(harness: Harness) -> None:
    await harness.fund(500)
    request = JobCreateRequest(query="Show Lumen", options=options("Lumen"))

    view = await harness.service.create(harness.session, harness.user_id, request, harness.key())

    subject = harness.safety.subjects[-1]
    assert (subject.subject_type, subject.subject_id) == (SubjectType.QUERY, view.id)
    assert subject.text == f"Show Lumen\n\n{fields_text(product('Lumen'))}"


async def test_fields_of_a_catalog_topic_job_are_screened_without_the_topic(harness: Harness) -> None:
    await harness.fund(500)
    topic = harness.topics.add("How DNS works")

    await harness.service.create(
        harness.session, harness.user_id, JobCreateRequest(topic_id=topic.id, options=options("Lumen")), harness.key()
    )

    assert harness.safety.subjects[-1].text == fields_text(product("Lumen"))


async def test_an_injected_field_is_refused_by_the_estimate_and_the_quote(screened: Screened) -> None:
    harness = screened.harness

    with pytest.raises(ContentBlockedError):
        await screened.service.estimate(
            harness.session, harness.user_id, EstimateRequest(options=options(f"Lumen {INJECTED}"))
        )
    with pytest.raises(ContentBlockedError):
        await screened.service.quote(
            harness.session,
            harness.user_id,
            CreateQuoteRequest(kind="create", options=options(f"Lumen {INJECTED}")),
        )


async def test_a_field_under_review_still_gets_an_estimate(screened: Screened) -> None:
    harness = screened.harness

    estimate = await screened.service.estimate(
        harness.session, harness.user_id, EstimateRequest(options=options(f"Lumen {HELD}"))
    )

    assert estimate.video_type == "product-demo"


async def test_an_estimate_without_fields_is_not_screened(harness: Harness) -> None:
    await harness.service.estimate(
        harness.session, harness.user_id, EstimateRequest(options=JobOptionsRequest(duration_seconds=60))
    )

    assert harness.safety.subjects == []
