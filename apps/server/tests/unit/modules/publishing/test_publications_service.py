from datetime import timedelta
from uuid import UUID

import pytest
from pydantic import ValidationError
from tests.fakes.publications import OTHER_USER, PublicationRig, make_rig
from tests.fakes.publishing import USER
from tests.unit.modules.publishing.engine_support import create, funded_rig, target_input

from motionile.core.pagination import Cursor
from motionile.modules.media import Aspect
from motionile.modules.publishing.domain import Platform, PublicationStatus, TargetStatus
from motionile.modules.publishing.exceptions import (
    JobNotPublishableError,
    PublicationJobNotFoundError,
    PublicationNotEditableError,
    PublicationNotFoundError,
    PublicationScheduleInvalidError,
    PublicationTargetsInvalidError,
)
from motionile.modules.publishing.providers import ProviderCallError, ProviderLimits, Stage
from motionile.modules.publishing.publication_schemas import (
    PublicationCreateRequest,
    PublicationUpdateRequest,
    PublicationView,
    TargetResolveRequest,
)


async def test_create_builds_targets_with_defaults_from_the_spec_and_the_job() -> None:
    rig = await funded_rig()
    rig.set_spec(Platform.YOUTUBE, aspects=["9:16", "16:9"], title_max_chars=100)
    job = rig.add_job(aspects=(Aspect.LANDSCAPE,), title="How TCP works")
    youtube = rig.add_account(Platform.YOUTUBE)

    view = await create(rig, job, [youtube], hashtags=["#tcp", "networking"])

    assert view.status is PublicationStatus.DRAFT
    assert view.master_caption == "A short video about TCP"
    target = view.targets[0]
    assert target.aspect is Aspect.LANDSCAPE
    assert target.title == "How TCP works"
    assert target.caption == "A short video about TCP"
    assert target.hashtags == ["tcp", "networking"]
    assert target.status is TargetStatus.PENDING
    assert target.account is not None
    assert target.account.handle == "@youtube"
    assert view.summary.total == 1
    assert rig.feed.types() == ["publication.created"]


async def test_create_lets_the_user_override_the_aspect_the_caption_and_the_settings() -> None:
    rig = await funded_rig()
    job = rig.add_job()
    youtube = rig.add_account(Platform.YOUTUBE)

    view = await create(
        rig, job, [youtube], aspect="9:16", caption="Short version", settings={"privacy": "private", "kids": False}
    )

    target = view.targets[0]
    assert target.aspect is Aspect.PORTRAIT
    assert target.caption == "Short version"
    assert target.settings == {
        "privacy": "private",
        "kids": False,
        "aiDisclosure": False,
        "contains_synthetic_media": False,
    }


async def test_create_makes_a_blog_target_depend_on_the_youtube_target() -> None:
    rig = await funded_rig()
    job = rig.add_job()
    youtube = rig.add_account(Platform.YOUTUBE)
    blog = rig.add_account(Platform.DEVTO)

    view = await create(rig, job, [blog, youtube])

    by_platform = {target.platform: target for target in view.targets}
    assert by_platform[Platform.DEVTO].depends_on == [by_platform[Platform.YOUTUBE].id]
    assert by_platform[Platform.YOUTUBE].depends_on == []


async def test_create_without_a_video_target_leaves_the_blog_independent() -> None:
    rig = await funded_rig()
    job = rig.add_job()
    blog = rig.add_account(Platform.DEVTO)

    view = await create(rig, job, [blog])

    assert view.targets[0].depends_on == []


async def test_create_with_embed_disabled_has_no_dependency() -> None:
    rig = await funded_rig()
    job = rig.add_job()
    youtube = rig.add_account(Platform.YOUTUBE)
    blog = rig.add_account(Platform.DEVTO)
    request = PublicationCreateRequest(
        job_id=job.id,
        targets=[target_input(youtube), target_input(blog, settings={"embedVideo": False})],
    )

    view = await rig.service.create(USER, request)

    assert all(not target.depends_on for target in view.targets)


async def test_create_rejects_duplicate_and_foreign_accounts() -> None:
    rig = await funded_rig()
    job = rig.add_job()
    mine = rig.add_account(Platform.YOUTUBE)
    theirs = rig.add_account(Platform.DEVTO, user_id=OTHER_USER)

    with pytest.raises(PublicationTargetsInvalidError) as duplicate:
        await create(rig, job, [mine, mine])
    with pytest.raises(PublicationTargetsInvalidError) as foreign:
        await create(rig, job, [theirs])

    assert {error.type for error in duplicate.value.errors} == {"duplicate_account"}
    assert [error.type for error in foreign.value.errors] == ["account_not_found"]
    assert rig.world.publications == {}


async def test_create_rejects_an_unsupported_aspect_and_a_disconnected_account() -> None:
    rig = await funded_rig()
    rig.set_spec(Platform.DEVTO, aspects=["16:9"], title_max_chars=100)
    job = rig.add_job()
    blog = rig.add_account(Platform.DEVTO)
    gone = rig.add_account(Platform.YOUTUBE)
    rig.world.accounts[gone].status = "disconnected"

    with pytest.raises(PublicationTargetsInvalidError) as unsupported:
        await create(rig, job, [blog], aspect="9:16")
    with pytest.raises(PublicationTargetsInvalidError) as disconnected:
        await create(rig, job, [gone])

    assert unsupported.value.errors[0].type == "aspect_unsupported"
    assert disconnected.value.errors[0].type == "account_not_found"


async def test_create_needs_a_finished_job_the_user_owns() -> None:
    rig = await funded_rig()
    account = rig.add_account(Platform.YOUTUBE)
    stranger_job = rig.add_job(OTHER_USER)
    unfinished = rig.jobs.add(USER, None)
    request = PublicationCreateRequest(job_id=unfinished, targets=[target_input(account)])

    with pytest.raises(PublicationJobNotFoundError):
        await create(rig, stranger_job, [account])
    with pytest.raises(JobNotPublishableError):
        await rig.service.create(USER, request)


async def test_create_resolves_a_naive_schedule_in_the_users_time_zone() -> None:
    rig = await funded_rig()
    job = rig.add_job()
    account = rig.add_account(Platform.YOUTUBE)
    local = (rig.clock.now() + timedelta(days=1)).replace(tzinfo=None)

    view = await create(rig, job, [account], scheduled_at=local, timezone="Asia/Kolkata")

    assert view.timezone == "Asia/Kolkata"
    assert view.scheduled_at == (local - timedelta(hours=5, minutes=30)).replace(tzinfo=rig.clock.now().tzinfo)
    assert view.status is PublicationStatus.DRAFT


async def test_create_rejects_a_schedule_in_the_past_or_too_far_ahead() -> None:
    rig = await funded_rig()
    job = rig.add_job()
    account = rig.add_account(Platform.YOUTUBE)
    now = rig.clock.now()

    with pytest.raises(PublicationScheduleInvalidError) as past:
        await create(rig, job, [account], scheduled_at=now - timedelta(minutes=1))
    with pytest.raises(PublicationScheduleInvalidError) as far:
        await create(rig, job, [account], scheduled_at=now + timedelta(days=31))

    assert past.value.code == "schedule_in_past"
    assert far.value.code == "schedule_too_far"


def test_requests_forbid_unknown_fields_and_bound_every_value() -> None:
    account = UUID(int=1)
    with pytest.raises(ValidationError):
        target_input(account, surprise=True)
    with pytest.raises(ValidationError):
        PublicationCreateRequest(job_id=UUID(int=2), targets=[])
    with pytest.raises(ValidationError):
        PublicationCreateRequest(job_id=UUID(int=2), timezone="Mars/Olympus", targets=[target_input(account)])
    with pytest.raises(ValidationError):
        target_input(account, settings={f"k{i}": i for i in range(30)})
    with pytest.raises(ValidationError):
        target_input(account, hashtags=["two words"])
    with pytest.raises(ValidationError):
        PublicationUpdateRequest()
    with pytest.raises(ValidationError):
        TargetResolveRequest(outcome="published", url="http://insecure.example/post")
    with pytest.raises(ValidationError):
        TargetResolveRequest(outcome="retry", url="https://example.com/post")


async def test_get_and_list_are_scoped_to_the_owner() -> None:
    rig = await funded_rig()
    job = rig.add_job()
    account = rig.add_account(Platform.YOUTUBE)
    view = await create(rig, job, [account])

    assert (await rig.service.get(USER, view.id)).id == view.id
    with pytest.raises(PublicationNotFoundError):
        await rig.service.get(OTHER_USER, view.id)
    assert (await rig.service.list_publications(OTHER_USER, None, 10, status=None, job_id=None)).items == []


async def test_list_pages_newest_first_and_filters_by_status_and_job() -> None:
    rig = await funded_rig()
    job = rig.add_job()
    other_job = rig.add_job()
    account = rig.add_account(Platform.YOUTUBE)
    first = await create(rig, job, [account])
    rig.clock.advance(timedelta(minutes=1))
    second = await create(rig, other_job, [account])
    rig.clock.advance(timedelta(minutes=1))
    third = await create(rig, job, [account])

    page = await rig.service.list_publications(USER, None, 2, status=None, job_id=None)
    rest = await rig.service.list_publications(USER, page.next_cursor, 2, status=None, job_id=None)
    by_job = await rig.service.list_publications(USER, None, 10, status=None, job_id=other_job.id)
    drafts = await rig.service.list_publications(USER, None, 10, status=PublicationStatus.DRAFT, job_id=None)
    published = await rig.service.list_publications(USER, None, 10, status=PublicationStatus.COMPLETED, job_id=None)

    assert [item.id for item in page.items] == [third.id, second.id]
    assert isinstance(page.next_cursor, Cursor)
    assert [item.id for item in rest.items] == [first.id]
    assert rest.next_cursor is None
    assert [item.id for item in by_job.items] == [second.id]
    assert len(drafts.items) == 3
    assert published.items == []
    assert page.items[0].platforms == [Platform.YOUTUBE]


async def test_update_edits_a_draft_and_replaces_targets() -> None:
    rig = await funded_rig()
    job = rig.add_job()
    youtube = rig.add_account(Platform.YOUTUBE)
    blog = rig.add_account(Platform.DEVTO)
    view = await create(rig, job, [youtube])

    updated = await rig.service.update(
        USER,
        view.id,
        PublicationUpdateRequest(
            master_caption="New master",
            targets=[target_input(youtube, caption="Own caption"), target_input(blog)],
        ),
    )

    assert updated.master_caption == "New master"
    assert {target.platform for target in updated.targets} == {Platform.YOUTUBE, Platform.DEVTO}
    kept = next(target for target in updated.targets if target.platform is Platform.YOUTUBE)
    assert kept.id == view.targets[0].id
    assert kept.caption == "Own caption"
    added = next(target for target in updated.targets if target.platform is Platform.DEVTO)
    assert added.caption == "New master"
    assert added.depends_on == [kept.id]

    removed = await rig.service.update(USER, view.id, PublicationUpdateRequest(targets=[target_input(blog)]))
    assert [target.platform for target in removed.targets] == [Platform.DEVTO]
    assert removed.targets[0].depends_on == []


async def test_update_can_clear_the_schedule_and_is_limited_to_drafts_and_owners() -> None:
    rig = await funded_rig()
    job = rig.add_job()
    account = rig.add_account(Platform.YOUTUBE)
    when = rig.clock.now() + timedelta(days=2)
    view = await create(rig, job, [account], scheduled_at=when)

    cleared = await rig.service.update(USER, view.id, PublicationUpdateRequest(scheduled_at=None))
    with pytest.raises(PublicationNotFoundError):
        await rig.service.update(OTHER_USER, view.id, PublicationUpdateRequest(master_caption="x"))
    rig.world.publications[view.id].status = "publishing"
    with pytest.raises(PublicationNotEditableError):
        await rig.service.update(USER, view.id, PublicationUpdateRequest(master_caption="x"))

    assert cleared.scheduled_at is None


async def test_validate_reports_per_target_limits_with_the_platform_counting_rules() -> None:
    rig = await funded_rig()
    rig.set_spec(
        Platform.YOUTUBE,
        aspects=["16:9"],
        title_max_chars=10,
        caption_max_chars=20,
        hashtag_max=1,
        required_settings=["madeForKids"],
        counting_method="characters",
    )
    job = rig.add_job()
    youtube = rig.add_account(Platform.YOUTUBE)
    view = await create(
        rig, job, [youtube], caption="x" * 30, title="A title that is far too long", hashtags=["a", "b"]
    )

    report = await rig.service.validate(USER, view.id)

    codes = {issue.code for issue in report.targets[0].issues}
    assert not report.valid
    assert {"caption_too_long", "title_too_long", "too_many_hashtags", "setting_required"} <= codes
    assert next(issue for issue in report.targets[0].issues if issue.code == "setting_required").field == (
        "settings.madeForKids"
    )


async def test_validate_counts_x_posts_by_weight() -> None:
    rig = await funded_rig((Platform.X,))
    rig.set_spec(Platform.X, aspects=["16:9"], caption_max_chars=280, counting_method="x_weighted")
    job = rig.add_job()
    account = rig.add_account(Platform.X)
    fits = await create(rig, job, [account], caption="a" * 280)
    rig.world.targets[fits.targets[0].id].caption = "あ" * 141

    report = await rig.service.validate(USER, fits.id)

    assert [issue.code for issue in report.targets[0].issues] == ["caption_too_long"]


async def test_validate_flags_account_state_scopes_flags_and_aspect() -> None:
    rig = await funded_rig()
    rig.set_spec(Platform.YOUTUBE, aspects=["16:9"], title_max_chars=100)
    job = rig.add_job()
    youtube = rig.add_account(Platform.YOUTUBE)
    blog = rig.add_account(Platform.DEVTO)
    view = await create(rig, job, [youtube, blog])
    rig.world.accounts[youtube].status = "expired"
    rig.harness.gate.enabled.discard(Platform.DEVTO.flag_key)
    rig.world.targets[view.targets[0].id].aspect = "9:16"

    report = await rig.service.validate(USER, view.id)

    by_platform = {item.platform: {issue.code for issue in item.issues} for item in report.targets}
    assert "account_needs_reconnect" in by_platform[Platform.YOUTUBE]
    assert "aspect_unsupported" in by_platform[Platform.YOUTUBE]
    assert "platform_not_enabled" in by_platform[Platform.DEVTO]

    rig.world.accounts[youtube].status = "active"
    rig.world.accounts[youtube].scopes = ["https://www.googleapis.com/auth/youtube.readonly"]
    scoped = await rig.service.validate(USER, view.id)
    assert "scopes_missing" in {issue.code for item in scoped.targets for issue in item.issues}


async def test_validate_applies_the_live_limits_of_the_account() -> None:
    rig = await funded_rig((Platform.YOUTUBE,))
    job = rig.add_job(duration_ms=90_000)
    youtube = rig.add_account(Platform.YOUTUBE)
    view = await create(rig, job, [youtube], aspect="16:9", settings={"privacy_status": "friends"})
    rig.script.limits = ProviderLimits(
        max_duration_ms=60_000, max_size_bytes=1_000, remaining_posts=0, privacy_options=("public", "private")
    )

    report = await rig.service.validate(USER, view.id)

    codes = {issue.code for issue in report.targets[0].issues}
    assert {"duration_too_long", "file_too_large", "quota_exhausted", "privacy_not_allowed"} <= codes
    assert not report.valid


async def test_validate_downgrades_unavailable_live_limits_to_a_warning() -> None:
    rig, view = await single_youtube()
    rig.script.fail_next(Stage.LIMITS, ProviderCallError("down", status_code=503))

    report = await rig.service.validate(USER, view.id)

    issue = report.targets[0].issues[0]
    assert (issue.code, issue.severity) == ("live_limits_unavailable", "warning")
    assert report.valid


async def single_youtube() -> tuple[PublicationRig, PublicationView]:
    rig = await funded_rig((Platform.YOUTUBE,))
    job = rig.add_job()
    account = rig.add_account(Platform.YOUTUBE)
    view = await create(rig, job, [account], aspect="16:9")
    return rig, view


async def test_validate_requires_an_article_for_blogs_and_checks_the_schedule() -> None:
    rig = await funded_rig((Platform.DEVTO,))
    job = rig.add_job()
    blog = rig.add_account(Platform.DEVTO)
    view = await create(rig, job, [blog], master_caption=None, aspect="16:9")
    rig.world.publications[view.id].scheduled_at = rig.clock.now() - timedelta(minutes=5)

    report = await rig.service.validate(USER, view.id)

    assert {issue.code for issue in report.targets[0].issues} == {"article_required"}
    assert [issue.code for issue in report.issues] == ["schedule_in_past"]
    assert not report.valid


async def test_validate_is_scoped_to_the_owner() -> None:
    rig, view = await single_youtube()
    with pytest.raises(PublicationNotFoundError):
        await rig.service.validate(OTHER_USER, view.id)


async def test_estimate_prices_each_target_from_the_runtime_settings() -> None:
    rig = await funded_rig((Platform.YOUTUBE, Platform.X))
    rig.set_spec(Platform.X, aspects=["16:9"], caption_max_chars=280, counting_method="x_weighted")
    rig.runtime.credits[Platform.X] = 2
    job = rig.add_job()
    youtube = rig.add_account(Platform.YOUTUBE)
    x_account = rig.add_account(Platform.X)
    view = await create(rig, job, [youtube, x_account], aspect="16:9")

    estimate = await rig.service.estimate(USER, view.id)

    by_platform = {line.platform: line for line in estimate.targets}
    assert by_platform[Platform.YOUTUBE].total_credits == 0
    assert by_platform[Platform.X].platform_credits == 2
    assert estimate.total_credits == 2
    assert estimate.available_credits == 1_000
    assert estimate.affordable
    assert not any(line.needs_render for line in estimate.targets)
    assert rig.pricing.durations == []


async def test_estimate_charges_one_render_only_rendition_per_missing_aspect() -> None:
    rig = await funded_rig((Platform.YOUTUBE, Platform.LINKEDIN))
    rig.set_spec(Platform.LINKEDIN, aspects=["16:9", "9:16"], title_max_chars=100)
    rig.runtime.credits[Platform.YOUTUBE] = 1
    rig.runtime.credits[Platform.LINKEDIN] = 1
    job = rig.add_job(aspects=(Aspect.LANDSCAPE,))
    first = rig.add_account(Platform.YOUTUBE)
    second = rig.add_account(Platform.LINKEDIN)
    view = await create(rig, job, [first, second], aspect="9:16")

    estimate = await rig.service.estimate(USER, view.id)

    assert all(line.needs_render for line in estimate.targets)
    assert sorted(line.rendition_credits for line in estimate.targets) == [0, 5]
    assert estimate.total_credits == 2 + 5
    assert rig.pricing.durations == [60_000]


async def test_estimate_reports_when_the_wallet_cannot_cover_it() -> None:
    rig = make_rig((Platform.X,))
    rig.set_spec(Platform.X, aspects=["16:9"], caption_max_chars=280)
    rig.runtime.credits[Platform.X] = 3
    job = rig.add_job()
    account = rig.add_account(Platform.X)
    view = await create(rig, job, [account], aspect="16:9")

    estimate = await rig.service.estimate(USER, view.id)

    assert not estimate.affordable
    assert estimate.available_credits == 0
    with pytest.raises(PublicationNotFoundError):
        await rig.service.estimate(OTHER_USER, view.id)
