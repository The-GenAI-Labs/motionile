from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from tests.fakes.publications import OTHER_USER, PublicationRig, make_rig
from tests.fakes.publishing import USER, provider_config_for
from tests.unit.modules.publishing.engine_support import create, funded_rig

from motionile.core.errors import AppError
from motionile.modules.media import Aspect, RenderOptionsInvalidError
from motionile.modules.publishing.domain import Platform, PublicationStatus, TargetResolution, TargetStatus
from motionile.modules.publishing.events import AccountNeedsReconnect
from motionile.modules.publishing.providers import (
    AccountContext,
    ErrorClass,
    ErrorRule,
    PostState,
    ProviderCallError,
    PublishRequest,
    PublishResult,
    Stage,
    StatusResult,
    UploadHandle,
)
from motionile.modules.publishing.providers.fake import FakeProvider, fake_descriptor
from motionile.modules.publishing.publication_schemas import PublicationView

SESSION_LOST = ProviderCallError("session gone", status_code=404)


class WorkerKilled(BaseException):
    pass


async def started(
    platforms: tuple[Platform, ...] = (Platform.YOUTUBE,),
    *,
    prices: dict[Platform, int] | None = None,
    aspects: tuple[Aspect, ...] = (Aspect.LANDSCAPE,),
    aspect: str = "16:9",
    **fields: Any,
) -> tuple[PublicationRig, PublicationView]:
    rig = await funded_rig(platforms, 1_000)
    rig.runtime.credits.update(prices or {})
    job = rig.add_job(aspects=aspects)
    accounts = [rig.add_account(platform) for platform in platforms]
    view = await create(rig, job, accounts, aspect=aspect, **fields)
    published = await rig.flow.publish(USER, view.id)
    rig.script.calls.clear()
    return rig, published


def target_of(view: PublicationView, platform: Platform = Platform.YOUTUBE) -> UUID:
    return next(target.id for target in view.targets if target.platform is platform)


def state_of(rig: PublicationRig, target_id: UUID) -> dict[str, Any]:
    return rig.target(target_id).state


async def test_a_single_target_runs_every_stage_publishes_and_commits_its_credits() -> None:
    rig, view = await started(prices={Platform.YOUTUBE: 3})
    target_id = view.targets[0].id

    await rig.pump()

    target = rig.target(target_id)
    assert target.status == "published"
    assert target.external_url is not None
    assert target.external_url.startswith("https://fake-platform.example/")
    assert (target.attempts, target.credits_reserved, target.credits_charged) == (1, 3, 3)
    assert target.published_at == rig.clock.now()
    assert rig.publication(view.id).status == "completed"
    assert rig.publication(view.id).completed_at == rig.clock.now()
    assert rig.script.calls == [Stage.PREPARE, Stage.UPLOAD, Stage.PUBLISH]
    assert await rig.wallet() == (997, 0)
    assert len(rig.notifier.finished_summaries) == 1
    assert rig.notifier.finished_summaries[0].status == "completed"
    types = rig.feed.types()
    for expected in ("target.uploading", "target.publishing", "target.published", "publication.completed"):
        assert expected in types
    request = rig.script.requests[0]
    assert request.video is not None
    assert request.video.signed_url is None
    assert request.caption == "A short video about TCP"
    assert request.thumbnail is not None


async def test_pull_based_platforms_receive_a_signed_url_for_the_video() -> None:
    rig, _ = await started((Platform.INSTAGRAM,))

    await rig.pump()

    video = rig.script.requests[0].video
    assert video is not None
    assert video.signed_url is not None
    assert rig.media.pull_ttls == [provider_config_for(Platform.INSTAGRAM, "default").pull_url_ttl]


async def test_a_blog_waits_for_the_video_and_embeds_its_live_url() -> None:
    rig, view = await started((Platform.YOUTUBE, Platform.DEVTO))
    youtube, blog = target_of(view), target_of(view, Platform.DEVTO)
    assert [item.target_id for item in rig.dispatch.queue] == [youtube]

    await rig.pump()

    assert rig.target(blog).status == "published"
    video_url = rig.target(youtube).external_url
    blog_request = rig.script.requests[-1]
    assert blog_request.embed_url == video_url
    assert blog_request.video is None
    assert blog_request.thumbnail is not None
    assert rig.shares.calls == []
    assert rig.publication(view.id).status == "completed"
    assert state_of(rig, blog)["embed"]["source"] == "video"


async def test_a_blog_falls_back_to_the_share_page_when_the_video_fails() -> None:
    rig, view = await started((Platform.YOUTUBE, Platform.DEVTO))
    youtube, blog = target_of(view), target_of(view, Platform.DEVTO)
    rig.script.fail_next(Stage.PUBLISH, ProviderCallError("bad", status_code=400))

    await rig.pump()

    assert rig.target(youtube).status == "failed"
    assert rig.target(blog).status == "published"
    assert rig.script.requests[-1].embed_url == f"https://motionile.test/v/share-{str(view.job_id)[-6:]}"
    assert rig.shares.calls == [(view.job_id, False)]
    assert rig.publication(view.id).status == "partially_failed"
    assert state_of(rig, blog)["embed"]["source"] == "share"


async def test_a_blog_without_a_selected_video_uses_the_share_page_with_the_owners_indexing_choice() -> None:
    rig, view = await started((Platform.DEVTO,), settings={"shareAllowIndexing": True})

    await rig.pump()

    assert rig.shares.calls == [(view.job_id, True)]
    assert rig.script.requests[0].embed_url is not None


async def test_a_blog_that_opts_out_of_the_embed_gets_no_video_link() -> None:
    rig, _ = await started((Platform.DEVTO,), settings={"embedVideo": False})

    await rig.pump()

    assert rig.script.requests[0].embed_url is None
    assert rig.shares.calls == []


async def test_a_canonical_url_can_point_at_the_share_page() -> None:
    rig, _ = await started((Platform.DEVTO,), settings={"canonicalToShare": True, "embedVideo": False})

    await rig.pump()

    assert rig.script.requests[0].canonical_url is not None
    assert len(rig.shares.calls) == 1


async def test_a_transient_upload_failure_retries_with_backoff_and_resumes_from_the_checkpoint() -> None:
    rig, view = await started(prices={Platform.YOUTUBE: 3})
    target_id = view.targets[0].id
    rig.script.fail_next(Stage.UPLOAD, ProviderCallError("blip", status_code=503))

    await rig.pump()

    target = rig.target(target_id)
    assert target.status == "pending"
    assert target.attempts == 1
    assert target.next_attempt_at == rig.clock.now() + timedelta(seconds=30)
    assert target.error_class == "transient"
    assert [item.delay for item in rig.dispatch.queue] == [timedelta(seconds=30)]
    assert state_of(rig, target_id)["upload"]["state"] == {"session": "fake-session"}
    assert await rig.wallet() == (1_000, 3)

    await rig.run_next_delayed()

    assert rig.target(target_id).status == "published"
    assert rig.target(target_id).attempts == 2
    assert rig.script.calls == [Stage.PREPARE, Stage.UPLOAD, Stage.UPLOAD, Stage.PUBLISH]
    assert rig.script.handles[-1].state == {"session": "fake-session"}


async def test_a_target_fails_after_the_maximum_attempts_and_releases_its_credits() -> None:
    rig, view = await started(prices={Platform.YOUTUBE: 3})
    target_id = view.targets[0].id
    for _ in range(3):
        rig.script.fail_next(Stage.UPLOAD, ProviderCallError("blip", status_code=503))

    await rig.pump()
    await rig.run_next_delayed()
    assert rig.target(target_id).next_attempt_at == rig.clock.now() + timedelta(seconds=60)
    await rig.run_next_delayed()

    target = rig.target(target_id)
    assert (target.status, target.attempts, target.last_error_code) == ("failed", 3, "platform_transient")
    assert await rig.wallet() == (1_000, 0)
    assert rig.publication(view.id).status == "failed"
    assert len(rig.notifier.finished_summaries) == 1


async def test_a_rate_limited_post_goes_back_to_pending_without_using_an_attempt() -> None:
    rig, view = await started()
    target_id = view.targets[0].id
    rig.script.fail_next(
        Stage.PUBLISH, ProviderCallError("slow down", status_code=429, retry_after=timedelta(seconds=120))
    )

    await rig.pump()

    target = rig.target(target_id)
    assert (target.status, target.attempts, target.error_class) == ("pending", 0, "rate_limited")
    assert target.next_attempt_at == rig.clock.now() + timedelta(seconds=120)
    assert [item.delay for item in rig.dispatch.queue] == [timedelta(seconds=120)]
    assert rig.publication(view.id).status == "publishing"

    await rig.run_next_delayed()

    assert rig.target(target_id).status == "published"
    assert rig.script.calls == [Stage.PREPARE, Stage.UPLOAD, Stage.PUBLISH, Stage.PUBLISH]


async def test_the_platform_throttle_reschedules_without_touching_the_provider() -> None:
    rig, view = await started()
    target_id = view.targets[0].id
    rig.throttle.denials.append(timedelta(minutes=10))

    await rig.pump()

    target = rig.target(target_id)
    assert (target.status, target.attempts, target.last_error_code) == ("pending", 0, "platform_rate_limited")
    assert [item.delay for item in rig.dispatch.queue] == [timedelta(minutes=10)]
    assert rig.script.calls == []

    await rig.run_next_delayed()

    assert rig.target(target_id).status == "published"
    platform, account, limits = rig.throttle.calls[0]
    assert (platform, account) == (Platform.YOUTUBE, rig.target(target_id).connected_account_id)
    assert (limits.per_hour, limits.per_day, limits.account_per_day) == (60, None, None)


async def test_an_early_run_waits_for_the_scheduled_retry_time() -> None:
    rig, view = await started()
    target_id = view.targets[0].id
    rig.throttle.denials.append(timedelta(minutes=10))
    await rig.pump()
    rig.dispatch.queue.clear()

    await rig.runner.run(USER, view.id, target_id)

    assert rig.target(target_id).status == "pending"
    assert [item.delay for item in rig.dispatch.queue] == [timedelta(minutes=10)]


async def test_an_authentication_failure_expires_the_account_and_fails_the_target() -> None:
    rig, view = await started(prices={Platform.YOUTUBE: 3})
    target_id = view.targets[0].id
    rig.script.fail_next(Stage.PUBLISH, ProviderCallError("token revoked", status_code=401))

    await rig.pump()

    target = rig.target(target_id)
    assert (target.status, target.error_class) == ("failed", "auth")
    assert rig.world.accounts[target.connected_account_id].status == "expired"
    assert [type(event) for event in rig.world.events] == [AccountNeedsReconnect]
    assert await rig.wallet() == (1_000, 0)


async def test_a_validation_failure_fails_with_the_platform_message_and_never_retries() -> None:
    rig, view = await started()
    target_id = view.targets[0].id
    rig.script.fail_next(Stage.PUBLISH, ProviderCallError("The title is not allowed.", status_code=400))

    await rig.pump()

    target = rig.target(target_id)
    assert (target.status, target.error_class, target.last_error) == (
        "failed",
        "validation",
        "The title is not allowed.",
    )
    assert rig.script.calls.count(Stage.PUBLISH) == 1
    assert rig.dispatch.queue == []


async def test_a_rejected_post_fails_without_a_retry() -> None:
    rig, view = await started()
    rig.script.fail_next(Stage.PREPARE, ProviderCallError("forbidden", status_code=403))

    await rig.pump()

    assert rig.target(view.targets[0].id).error_class == "rejected"
    assert rig.target(view.targets[0].id).status == "failed"


async def test_an_ambiguous_post_creation_becomes_unknown_and_is_never_retried_blindly() -> None:
    rig, view = await started(prices={Platform.YOUTUBE: 3})
    target_id = view.targets[0].id
    rig.script.fail_next(Stage.PUBLISH, ProviderCallError("timeout", transport=True))

    await rig.pump()

    target = rig.target(target_id)
    assert target.status == "unknown"
    assert target.unknown_since == rig.clock.now()
    assert rig.script.calls.count(Stage.PUBLISH) == 1
    assert target.reconcile_attempts == 1
    assert rig.script.calls.count(Stage.FETCH_STATUS) == 1
    assert [item.kind for item in rig.dispatch.queue] == ["reconcile"]
    assert await rig.wallet() == (1_000, 3)
    assert rig.publication(view.id).status == "failed"
    assert rig.notifier.finished_summaries == []


async def test_reconciliation_that_finds_the_post_publishes_the_target_and_commits_its_credits() -> None:
    rig, view = await started(prices={Platform.YOUTUBE: 3})
    target_id = view.targets[0].id
    rig.script.fail_next(Stage.PUBLISH, ProviderCallError("timeout", transport=True))
    rig.script.status = StatusResult(PostState.PUBLISHED, "post-9", "https://fake-platform.example/post-9")

    await rig.pump()

    target = rig.target(target_id)
    assert (target.status, target.resolution) == ("published", TargetResolution.FETCH_STATUS.value)
    assert (target.external_post_id, target.external_url) == ("post-9", "https://fake-platform.example/post-9")
    assert target.credits_charged == 3
    assert rig.publication(view.id).status == "completed"
    assert await rig.wallet() == (997, 0)
    assert len(rig.notifier.finished_summaries) == 1
    query = rig.script.queries[0]
    assert query.title == "How TCP works"
    assert query.handle == UploadHandle(state={"session": "fake-session"}, bytes_sent=12_000_000, completed=True)


async def test_reconciliation_runs_again_after_the_delay_and_then_hands_the_target_to_the_user() -> None:
    rig, view = await started(prices={Platform.YOUTUBE: 3})
    target_id = view.targets[0].id
    rig.script.fail_next(Stage.PUBLISH, ProviderCallError("timeout", transport=True))
    await rig.pump()
    assert [item.delay for item in rig.dispatch.queue] == [timedelta(seconds=300)]

    await rig.run_next_delayed()

    target = rig.target(target_id)
    assert (target.status, target.reconcile_attempts) == ("unknown", 2)
    assert await rig.wallet() == (1_000, 0)
    assert rig.dispatch.queue == []
    assert len(rig.notifier.finished_summaries) == 1
    assert rig.notifier.finished_summaries[0].status == "failed"


async def test_reconciliation_that_sees_a_failure_fails_the_target_and_releases_credits() -> None:
    rig, view = await started(prices={Platform.YOUTUBE: 3})
    rig.script.fail_next(Stage.PUBLISH, ProviderCallError("timeout", transport=True))
    rig.script.status = StatusResult(PostState.FAILED, detail="Rejected by the platform.")

    await rig.pump()

    target = rig.target(view.targets[0].id)
    assert (target.status, target.last_error_code, target.last_error) == (
        "failed",
        "platform_reported_failed",
        "Rejected by the platform.",
    )
    assert await rig.wallet() == (1_000, 0)


async def test_a_blog_waits_for_an_unknown_video_to_be_reconciled_before_falling_back() -> None:
    rig, view = await started((Platform.YOUTUBE, Platform.DEVTO))
    youtube, blog = target_of(view), target_of(view, Platform.DEVTO)
    rig.script.fail_next(Stage.PUBLISH, ProviderCallError("timeout", transport=True))

    await rig.pump()

    assert rig.target(blog).status == "pending"
    assert rig.dispatch.queue[0].kind == "reconcile"

    await rig.run_next_delayed()
    await rig.pump()

    assert rig.target(youtube).status == "unknown"
    assert rig.target(blog).status == "published"
    assert state_of(rig, blog)["embed"]["source"] == "share"


async def test_a_worker_that_dies_during_the_upload_resumes_from_the_checkpoint() -> None:
    rig, view = await started()
    target_id = view.targets[0].id
    rig.script.fail_next(Stage.UPLOAD, WorkerKilled())

    with pytest.raises(WorkerKilled):
        await rig.runner.run(USER, view.id, target_id)

    killed = rig.target(target_id)
    assert (killed.status, killed.attempts) == ("uploading", 1)
    assert state_of(rig, target_id)["upload"]["completed"] is False

    await rig.runner.run(USER, view.id, target_id)

    assert rig.target(target_id).status == "published"
    assert rig.target(target_id).attempts == 1
    assert rig.script.calls == [Stage.PREPARE, Stage.UPLOAD, Stage.UPLOAD, Stage.PUBLISH]


async def test_a_worker_that_dies_after_the_post_call_started_leaves_the_target_unknown() -> None:
    rig, view = await started()
    target_id = view.targets[0].id
    rig.script.fail_next(Stage.PUBLISH, WorkerKilled())
    rig.dispatch.queue.clear()

    with pytest.raises(WorkerKilled):
        await rig.runner.run(USER, view.id, target_id)
    assert rig.target(target_id).status == "publishing"

    await rig.runner.run(USER, view.id, target_id)

    target = rig.target(target_id)
    assert (target.status, target.last_error_code) == ("unknown", "worker_interrupted")
    assert rig.script.calls.count(Stage.PUBLISH) == 1
    assert [item.kind for item in rig.dispatch.queue] == ["reconcile"]


async def test_the_runner_ignores_other_owners_cancelled_publications_and_settled_targets() -> None:
    rig, view = await started()
    target_id = view.targets[0].id

    await rig.runner.run(OTHER_USER, view.id, target_id)
    rig.publication(view.id).status = "cancelled"
    await rig.runner.run(USER, view.id, target_id)
    rig.publication(view.id).status = "publishing"
    rig.target(target_id).status = "published"
    await rig.runner.run(USER, view.id, target_id)

    assert rig.script.calls == []


async def test_a_missing_aspect_is_rendered_once_for_every_target_that_needs_it() -> None:
    rig, view = await started(
        (Platform.YOUTUBE, Platform.LINKEDIN),
        prices={Platform.YOUTUBE: 1, Platform.LINKEDIN: 1},
        aspect="9:16",
    )
    reserved = sorted(target.credits_reserved for target in view.targets)
    assert reserved == [1, 6]

    await rig.pump()

    assert len(rig.media.started) == 1
    render_id, aspect = rig.media.started[0]
    assert aspect is Aspect.PORTRAIT
    waiting = [rig.target(target.id) for target in view.targets]
    assert {target.status for target in waiting} == {"pending"}
    assert all(state_of(rig, target.id)["render"]["renderId"] == str(render_id) for target in view.targets)

    rig.media.finish(render_id, Aspect.PORTRAIT)
    await rig.pump(advance=True)

    assert {rig.target(target.id).status for target in view.targets} == {"published"}
    ready = rig.media.renders[render_id].files[0]
    assert {rig.target(target.id).rendition_id for target in view.targets} == {ready.rendition_id}
    assert len(rig.media.started) == 1
    assert await rig.wallet() == (993, 0)


async def test_a_later_publication_reuses_the_render_only_rendition() -> None:
    rig = await funded_rig((Platform.YOUTUBE,))
    job = rig.add_job()
    account = rig.add_account(Platform.YOUTUBE)
    first = await create(rig, job, [account], aspect="9:16")
    await rig.flow.publish(USER, first.id)
    await rig.pump()
    rig.media.finish(rig.media.started[0][0], Aspect.PORTRAIT)
    await rig.pump(advance=True)

    again = await create(rig, job, [account], aspect="9:16")
    estimate = await rig.service.estimate(USER, again.id)
    await rig.flow.publish(USER, again.id)
    await rig.pump()

    assert estimate.total_credits == 0
    assert not estimate.targets[0].needs_render
    assert len(rig.media.started) == 1
    assert rig.target(again.targets[0].id).status == "published"


async def test_a_failed_render_fails_the_target_and_releases_its_credits() -> None:
    rig, view = await started(aspect="9:16", prices={Platform.YOUTUBE: 1})
    target_id = view.targets[0].id
    await rig.pump()
    rig.media.fail(rig.media.started[0][0])

    await rig.run_next_delayed()

    target = rig.target(target_id)
    assert (target.status, target.last_error_code) == ("failed", "rendition_failed")
    assert "render" not in target.state
    assert await rig.wallet() == (1_000, 0)
    assert rig.script.calls == []


async def test_a_render_the_media_service_refuses_fails_the_target_with_its_code() -> None:
    rig, view = await started(aspect="9:16")
    rig.media.refuse_variant = RenderOptionsInvalidError("not repeatable", code="render_not_repeatable")

    await rig.pump()

    target = rig.target(view.targets[0].id)
    assert (target.status, target.last_error_code, target.error_class) == (
        "failed",
        "render_not_repeatable",
        "rejected",
    )
    assert isinstance(rig.media.refuse_variant, AppError)


class SessionLostProvider(FakeProvider):
    error_rules = (ErrorRule(ErrorClass.TRANSIENT, "upload_session_expired", status_codes=frozenset({404})),)

    async def publish(self, context: AccountContext, handle: UploadHandle, request: PublishRequest) -> PublishResult:
        result = await super().publish(context, handle, request)
        return PublishResult(
            result.external_post_id,
            result.external_url,
            {"warnings": ["thumbnail_not_permitted", "Not A Code", "privacy_forced_private"], "secret": "x"},
        )


def use_session_lost_provider(rig: PublicationRig) -> None:
    rig.harness.registry.replace(
        fake_descriptor(Platform.YOUTUBE),
        lambda config, http: SessionLostProvider(config, http, rig.script),
    )


async def test_a_lost_upload_session_is_answered_by_fetch_status_and_published_when_the_video_exists() -> None:
    rig, view = await started()
    use_session_lost_provider(rig)
    target_id = view.targets[0].id
    rig.script.fail_next(Stage.UPLOAD, SESSION_LOST)
    rig.script.status = StatusResult(PostState.PUBLISHED, "video-1", "https://fake-platform.example/video-1")

    await rig.pump()

    target = rig.target(target_id)
    assert (target.status, target.external_post_id) == ("published", "video-1")
    assert rig.script.calls == [Stage.PREPARE, Stage.UPLOAD, Stage.FETCH_STATUS]
    assert Stage.PUBLISH not in rig.script.calls


async def test_a_lost_upload_session_prepares_again_only_when_the_video_is_not_found() -> None:
    rig, view = await started()
    use_session_lost_provider(rig)
    target_id = view.targets[0].id
    rig.script.fail_next(Stage.UPLOAD, SESSION_LOST)

    await rig.pump()

    target = rig.target(target_id)
    assert target.status == "pending"
    assert "upload" not in target.state
    assert target.attempts == 1

    await rig.run_next_delayed()

    assert rig.target(target_id).status == "published"
    assert rig.script.calls == [
        Stage.PREPARE,
        Stage.UPLOAD,
        Stage.FETCH_STATUS,
        Stage.PREPARE,
        Stage.UPLOAD,
        Stage.PUBLISH,
    ]


async def test_a_lost_upload_session_with_a_processing_video_becomes_unknown() -> None:
    rig, view = await started()
    use_session_lost_provider(rig)
    rig.script.fail_next(Stage.UPLOAD, SESSION_LOST)
    rig.script.status = StatusResult(PostState.PROCESSING)

    await rig.runner.run(USER, view.id, view.targets[0].id)

    assert rig.target(view.targets[0].id).status == "unknown"


async def test_provider_warnings_reach_the_target_view_as_codes_only() -> None:
    rig, view = await started()
    use_session_lost_provider(rig)

    await rig.pump()

    shown = await rig.service.get(USER, view.id)
    assert shown.targets[0].warnings == ["thumbnail_not_permitted", "privacy_forced_private"]
    assert "secret" not in str(rig.target(view.targets[0].id).state)


async def test_mixed_outcomes_give_one_summary_and_a_partially_failed_publication() -> None:
    rig, view = await started((Platform.YOUTUBE, Platform.LINKEDIN))
    rig.set_spec(Platform.LINKEDIN, aspects=["16:9"], title_max_chars=100)
    rig.script.fail_next(Stage.PUBLISH, ProviderCallError("bad", status_code=400))

    await rig.pump()

    assert rig.publication(view.id).status == "partially_failed"
    assert len(rig.notifier.finished_summaries) == 1
    summary = rig.notifier.finished_summaries[0]
    assert sorted(line.status for line in summary.lines) == ["failed", "published"]
    assert PublicationStatus(rig.publication(view.id).status) is PublicationStatus.PARTIALLY_FAILED
    assert TargetStatus.FAILED.value in {line.status for line in summary.lines}


async def test_the_dispatcher_recovers_stalled_and_unreconciled_targets() -> None:
    rig, view = await started((Platform.YOUTUBE, Platform.LINKEDIN))
    rig.set_spec(Platform.LINKEDIN, aspects=["16:9"], title_max_chars=100)
    youtube, linkedin = target_of(view), target_of(view, Platform.LINKEDIN)
    rig.dispatch.queue.clear()
    working = rig.target(youtube)
    working.status = "uploading"
    working.last_attempt_at = rig.clock.now()
    unknown = rig.target(linkedin)
    unknown.status = "unknown"
    unknown.unknown_since = rig.clock.now()
    unknown.updated_at = rig.clock.now()
    rig.stall()

    report = await rig.dispatcher.run_once()

    assert report.recovered == 2
    assert {(item.kind, item.target_id) for item in rig.dispatch.queue} == {("run", youtube), ("reconcile", linkedin)}


def test_the_rig_builds_with_no_platform_requirements() -> None:
    assert make_rig((Platform.YOUTUBE,)).deps.clock is not None
