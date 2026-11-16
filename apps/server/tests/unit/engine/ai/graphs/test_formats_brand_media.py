from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from uuid import UUID, uuid4

from tests.fakes.pipeline import (
    StaticSkillCatalog,
    StaticSkillRouter,
    default_selected_skills,
    loaded_skill,
    make_job,
)
from tests.unit.engine.ai.graphs.support import Harness, build_harness

from motionile.engine.ai.graphs.run import RunOutcome
from motionile.engine.ai.graphs.stages import Stage
from motionile.engine.ai.job_options import JobOptions, JobStatus
from motionile.engine.ai.llm.models import LlmTask
from motionile.engine.ai.media_ports import SceneMediaResolver
from motionile.engine.ai.nodes.media import JobMedia, disclosure_of, run_media
from motionile.engine.ai.ports import (
    JobBrand,
    JobSnapshot,
    MediaInventory,
    SceneMediaRecord,
    SelectedSkills,
    SkillLayer,
    StoryboardOrigin,
)
from motionile.engine.ai.storyboard import Storyboard
from motionile.engine.ai.storyboard_v3 import MediaRequest, SceneV3, StoryboardV3
from motionile.engine.brand import BrandCopyRules, BrandPalette, BrandTokens, CaptionStyle, Pronunciation
from motionile.engine.brand.pronunciation import PronunciationPlan
from motionile.engine.media import MediaSource, SceneAssetRef
from motionile.engine.media.resolve import MediaJob
from motionile.engine.provenance import AiDisclosure
from motionile.engine.safety import Decision, ImageSubject, SafetyVerdict, SubjectType, TextSubject

REVIEW_ID = uuid4()


def format_skills() -> SelectedSkills:
    return replace(
        default_selected_skills(),
        format_skill=loaded_skill("educational-explainer", SkillLayer.FORMAT),
    )


def format_harness(job: JobSnapshot | None = None) -> Harness:
    skills = format_skills()
    return build_harness(job=job, router=StaticSkillRouter(skills), catalog=StaticSkillCatalog(skills))


def verdict(decision: Decision) -> SafetyVerdict:
    review = REVIEW_ID if decision is Decision.REVIEW else None
    return SafetyVerdict(decision=decision, reason_code=None, policy_code=None, review_id=review)


@dataclass
class ScriptedSafety:
    narration: list[Decision] = field(default_factory=list[Decision])
    subjects: list[TextSubject] = field(default_factory=list[TextSubject])

    async def check_text(self, subject: TextSubject) -> SafetyVerdict:
        self.subjects.append(subject)
        if subject.subject_type is SubjectType.NARRATION and self.narration:
            return verdict(self.narration.pop(0))
        return verdict(Decision.ALLOW)

    async def check_image(self, subject: ImageSubject, data: bytes, media_type: str) -> SafetyVerdict:
        del subject, data, media_type
        return verdict(Decision.ALLOW)


def brand_tokens() -> BrandTokens:
    return BrandTokens(
        palette=BrandPalette(
            background="#101010",
            surface="#202020",
            text="#FAFAFA",
            muted_text="#C8C8C8",
            accent="#FFB000",
            secondary="#3FA9F5",
        ),
        heading_family="Inter",
        body_family="Inter",
        caption_style=CaptionStyle(font="inter", text_color="#FFFFFF", background_color="#000000"),
    )


def job_brand(banned: Sequence[str] = ()) -> JobBrand:
    return JobBrand(
        profile_id=uuid4(),
        tokens=brand_tokens(),
        copy_rules=BrandCopyRules(
            tone_preset="friendly", language="en", niche="Developer tools", banned_words=list(banned)
        ),
        pronunciation=PronunciationPlan(entries=[Pronunciation(term="Motionile", spoken_as="motion isle")]),
    )


class StaticBrand:
    def __init__(self, brand: JobBrand) -> None:
        self.brand = brand
        self.calls = 0

    async def resolve(self, job: JobSnapshot) -> JobBrand | None:
        del job
        self.calls += 1
        return self.brand


def branded_job(brand: JobBrand) -> JobSnapshot:
    options = JobOptions.model_validate(
        {
            "durationSeconds": 30,
            "aspects": ["16:9"],
            "style": "minimal-dark",
            "voiceId": str(uuid4()),
            "language": "en",
            "brandProfileId": str(brand.profile_id),
        }
    )
    return make_job(options=options)


def user_text(harness: Harness, task: LlmTask, index: int = 0) -> str:
    call = harness.llm.calls_of(task)[index]
    return "\n".join(block for block in call.user_blocks if isinstance(block, str))


async def test_a_job_with_a_format_skill_plans_a_storyboard_at_version_three() -> None:
    harness = format_harness()

    assert await harness.run() is RunOutcome.FINISHED

    stored = harness.store.storyboards[0].content
    assert isinstance(stored, StoryboardV3)
    assert stored.video_type == "educational-explainer"
    planner = user_text(harness, LlmTask.PLAN)
    assert "storyboardVersion: 3" in planner
    assert "videoType: educational-explainer" in planner
    assert "promotional: no" in planner
    assert "maxMediaRequests: 4" in planner
    assert harness.store.disclosure is AiDisclosure.AI_ASSISTED


async def test_every_block_of_one_planner_call_shares_one_boundary_announced_in_the_context() -> None:
    harness = format_harness()

    await harness.run()

    blocks = [block for block in harness.llm.calls_of(LlmTask.PLAN)[0].user_blocks if isinstance(block, str)]
    values = {block.split('boundary="', 1)[1].split('"', 1)[0] for block in blocks}
    assert len(values) == 1
    (value,) = values
    assert sum(block.count(f"dataBoundary: {value}") for block in blocks) == 1
    second = [block for block in harness.llm.calls_of(LlmTask.CRITIQUE)[0].user_blocks if isinstance(block, str)]
    assert value not in "\n".join(second)


async def test_a_job_without_a_format_skill_keeps_the_legacy_storyboard() -> None:
    harness = build_harness()

    assert await harness.run() is RunOutcome.FINISHED

    stored = harness.store.storyboards[0].content
    assert isinstance(stored, Storyboard)
    assert "storyboardVersion: 3" not in user_text(harness, LlmTask.PLAN)


async def test_a_review_verdict_holds_the_job_after_saving_and_a_release_resumes_without_replanning() -> None:
    harness = format_harness()
    safety = ScriptedSafety(narration=[Decision.REVIEW])
    harness.deps = replace(harness.deps, safety=safety)

    assert await harness.run() is RunOutcome.HELD

    assert harness.store.job.status is JobStatus.HELD
    assert harness.store.held_reviews == [REVIEW_ID]
    assert len(harness.store.storyboards) == 1
    assert harness.tasks[LlmTask.SCENE] == 0
    narration = [subject for subject in safety.subjects if subject.subject_type is SubjectType.NARRATION]
    assert narration
    assert not narration[0].untrusted
    assert narration[0].job_id == harness.job_id

    harness.store.release_hold()
    plans = harness.tasks[LlmTask.PLAN]
    assert await harness.run() is RunOutcome.FINISHED

    assert harness.tasks[LlmTask.PLAN] == plans
    assert len(harness.store.storyboards) == 1


async def test_running_a_held_job_again_keeps_it_held_without_calling_a_model() -> None:
    harness = format_harness()
    harness.deps = replace(harness.deps, safety=ScriptedSafety(narration=[Decision.REVIEW]))
    assert await harness.run() is RunOutcome.HELD
    calls = dict(harness.tasks)
    stages = list(harness.store.stages)

    assert await harness.run() is RunOutcome.HELD

    assert harness.store.job.status is JobStatus.HELD
    assert dict(harness.tasks) == calls
    assert harness.store.stages == stages
    assert len(harness.store.storyboards) == 1


async def test_a_blocked_storyboard_is_planned_again_with_a_content_issue() -> None:
    harness = format_harness()
    harness.deps = replace(harness.deps, safety=ScriptedSafety(narration=[Decision.BLOCK]))

    assert await harness.run() is RunOutcome.FINISHED

    assert harness.tasks[LlmTask.PLAN] == 2
    assert "content_policy" in user_text(harness, LlmTask.PLAN, 1)


async def test_a_storyboard_blocked_twice_fails_the_job() -> None:
    harness = format_harness()
    harness.deps = replace(harness.deps, safety=ScriptedSafety(narration=[Decision.BLOCK, Decision.BLOCK]))

    assert await harness.run() is RunOutcome.FAILED

    assert harness.store.failure is not None
    assert harness.store.failure[0] == "content_blocked"
    assert not harness.store.storyboards


async def test_the_brand_reaches_the_planner_the_narrator_the_checks_and_the_render() -> None:
    brand = job_brand()
    harness = format_harness(branded_job(brand))
    lookup = StaticBrand(brand)
    harness.deps = replace(harness.deps, brand=lookup)

    assert await harness.run() is RunOutcome.FINISHED

    planner = user_text(harness, LlmTask.PLAN)
    assert "<brand_profile" in planner
    assert "niche: Developer tools" in planner
    assert f"brandProfileId: {brand.profile_id}" in planner
    assert harness.narrator.pronunciations == [brand.pronunciation]
    media = harness.renders.media[0]
    assert media is not None
    assert media.brand == brand.tokens
    assert media.pronunciation == brand.pronunciation
    assert harness.checker.media[0] is not None
    assert "/v1.1/" in harness.renders.started[0][1]
    assert lookup.calls == 1


async def test_banned_brand_words_send_the_storyboard_back_to_the_planner() -> None:
    harness = format_harness()
    first = await planned_v3(harness)
    word = first.scenes[0].narration.split()[0].strip(".,!?")
    brand = job_brand(banned=[word])
    banned = format_harness(branded_job(brand))
    banned.deps = replace(banned.deps, brand=StaticBrand(brand))

    await banned.run()

    assert banned.tasks[LlmTask.PLAN] >= 2
    assert "banned_word" in user_text(banned, LlmTask.PLAN, 1)


async def planned_v3(harness: Harness) -> StoryboardV3:
    await harness.run()
    stored = harness.store.storyboards[0].content
    assert isinstance(stored, StoryboardV3)
    return stored


def image_ref(alt: str = "A calm desk") -> SceneAssetRef:
    return SceneAssetRef(asset_id=uuid4(), kind="image", role="background", alt_text=alt, variants={"16:9": uuid4()})


@dataclass
class FakeSceneResolver:
    port: "FakeSceneMedia"

    async def resolve_scene(self, scene: SceneV3, job: MediaJob) -> list[SceneMediaRecord]:
        self.port.jobs.append(job)
        records = [
            SceneMediaRecord(
                scene_id=scene.id,
                request_key=request.id,
                status="ready",
                asset=image_ref(request.alt_text),
                source=MediaSource.GENERATED,
                generated_images=1,
            )
            for request in scene.media_requests
        ]
        self.port.records.extend(records)
        return records


@dataclass
class FakeSceneMedia:
    photographic: int = 0
    prepared: list[UUID] = field(default_factory=list[UUID])
    jobs: list[MediaJob] = field(default_factory=list[MediaJob])
    records: list[SceneMediaRecord] = field(default_factory=list[SceneMediaRecord])

    async def prepare(self, job: JobSnapshot) -> None:
        self.prepared.append(job.id)

    async def resolver(self, job: JobSnapshot) -> SceneMediaResolver:
        del job
        return FakeSceneResolver(self)

    async def inventory(self, job: JobSnapshot) -> MediaInventory:
        del job
        return MediaInventory(
            records=tuple(self.records),
            credits=("Photo by Ada on Pexels",),
            photographic_generated_images=self.photographic,
            generated_images=len(self.records),
        )


def with_media(storyboard: StoryboardV3) -> StoryboardV3:
    request = MediaRequest(
        id="desk", role="background", description="A calm wooden desk", aspects=["16:9"], alt_text="A calm desk"
    )
    first = storyboard.scenes[0].model_copy(update={"media_requests": [request]})
    return storyboard.model_copy(update={"scenes": [first, *storyboard.scenes[1:]]})


async def approved_media_harness(port: FakeSceneMedia) -> tuple[Harness, StoryboardV3]:
    source = format_harness()
    storyboard = with_media(await planned_v3(source))
    harness = format_harness()
    harness.deps = replace(harness.deps, media=port)
    stored = await harness.store.save_storyboard(harness.job_id, storyboard, StoryboardOrigin.PLANNER)
    await harness.store.approve_storyboard(harness.job_id, stored.id)
    harness.store.job = replace(harness.store.job, status=JobStatus.PLANNING)
    return harness, storyboard


async def test_the_media_node_resolves_each_scene_with_requests_and_announces_the_outcome() -> None:
    port = FakeSceneMedia()
    harness, storyboard = await approved_media_harness(port)

    await run_media(harness.deps, {"job_id": str(harness.job_id)})

    assert port.prepared == [harness.job_id]
    assert [job.scene_id for job in port.jobs] == [storyboard.scenes[0].id]
    job = port.jobs[0]
    assert job.video_type == "educational-explainer"
    assert job.option == "auto"
    assert not job.promotional
    assert job.call_key == f"{harness.job_id}:media:{storyboard.scenes[0].id}"
    ready = harness.store.events_of("scene.media_ready")
    assert [event.payload["requestId"] for event in ready] == ["desk"]
    assert Stage.MEDIA.value in harness.store.stage_names


async def test_the_media_node_does_nothing_without_media_requests() -> None:
    port = FakeSceneMedia()
    harness = format_harness()
    harness.deps = replace(harness.deps, media=port)
    await planned_v3(harness)

    assert port.prepared == []
    assert Stage.MEDIA.value not in harness.store.stage_names


def test_job_media_groups_ready_assets_by_scene_and_carries_credits() -> None:
    first, second = image_ref(), image_ref()
    inventory = MediaInventory(
        records=(
            SceneMediaRecord("hook", "a", "ready", first, MediaSource.STOCK),
            SceneMediaRecord("hook", "b", "fallback", None, None, "stock_no_match"),
            SceneMediaRecord("recap", "c", "ready", second, MediaSource.GENERATED),
        ),
        credits=("Photo by Ada on Pexels", "Photo by Ada on Pexels"),
    )

    media = JobMedia(inventory)

    assert media.assets == (first, second)
    assert media.assets_by_scene == {"hook": (first,), "recap": (second,)}
    assert media.credits == ("Photo by Ada on Pexels",)
    assert media.runtime_one_one
    assert not JobMedia().runtime_one_one


def test_disclosure_is_realistic_for_photographic_images_clips_or_a_cloned_voice() -> None:
    assert disclosure_of(MediaInventory(), cloned_voice=False) is AiDisclosure.AI_ASSISTED
    assert disclosure_of(MediaInventory(), cloned_voice=True) is AiDisclosure.REALISTIC_SYNTHETIC
    assert (
        disclosure_of(MediaInventory(photographic_generated_images=1), cloned_voice=False)
        is AiDisclosure.REALISTIC_SYNTHETIC
    )
    assert disclosure_of(MediaInventory(generated_clips=1), cloned_voice=False) is AiDisclosure.REALISTIC_SYNTHETIC


async def test_finalize_stores_the_disclosure_and_the_generated_image_count_from_the_inventory() -> None:
    port = FakeSceneMedia(photographic=1)
    port.records.append(SceneMediaRecord("hook", "a", "ready", image_ref(), MediaSource.GENERATED, generated_images=1))
    harness = format_harness()
    harness.deps = replace(harness.deps, media=port)

    assert await harness.run() is RunOutcome.FINISHED

    assert harness.store.disclosure is AiDisclosure.REALISTIC_SYNTHETIC
    assert harness.store.generated_images == 1
    media = harness.renders.media[0]
    assert media is not None
    assert media.credits == ("Photo by Ada on Pexels",)
