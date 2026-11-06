from dataclasses import replace
from uuid import UUID

import pytest
from pydantic import JsonValue
from tests.fakes.publications import PublicationRig
from tests.fakes.publishing import USER
from tests.unit.modules.publishing.engine_support import create, funded_rig

from motionile.core.ids import new_id
from motionile.engine.provenance import AiDisclosure, DisclosureMethod
from motionile.engine.provenance.disclosure import article_line, caption_line
from motionile.modules.publishing.disclosure import DISCLOSURE_SETTING, apply_disclosure, disclosure_view
from motionile.modules.publishing.domain import Platform, TargetStatus
from motionile.modules.publishing.exceptions import DisclosureRequiredError
from motionile.modules.publishing.models import PublicationTarget
from motionile.modules.publishing.ports import PublishableJob
from motionile.modules.publishing.providers import PublishRequest
from motionile.modules.publishing.providers.article_content import (
    DISCLOSURE_LINE_SETTING,
    article_from,
    caption_with_disclosure,
)
from motionile.modules.publishing.providers.linkedin import compose_commentary
from motionile.modules.publishing.publication_schemas import PublicationUpdateRequest
from motionile.modules.publishing.validation import check_disclosure

ASSISTED = AiDisclosure.AI_ASSISTED
REALISTIC = AiDisclosure.REALISTIC_SYNTHETIC
FIELD = "targets.0.settings.aiDisclosure"


def target(platform: Platform, settings: dict[str, JsonValue] | None = None) -> PublicationTarget:
    return PublicationTarget(
        id=new_id(),
        publication_id=new_id(),
        connected_account_id=new_id(),
        platform=platform.value,
        aspect="16:9",
        hashtags=[],
        settings=settings or {},
        depends_on=[],
        state={},
        status=TargetStatus.PENDING.value,
        attempts=0,
        reconcile_attempts=0,
        credits_reserved=0,
        credits_charged=0,
        ai_disclosure_required=False,
        ai_disclosure_applied=False,
        ai_disclosure_method=None,
    )


@pytest.mark.parametrize(
    ("platform", "native"),
    [
        (Platform.YOUTUBE, "contains_synthetic_media"),
        (Platform.INSTAGRAM, "is_ai_generated"),
        (Platform.FACEBOOK, "is_ai_generated"),
        (Platform.THREADS, "is_made_with_ai"),
        (Platform.TIKTOK, "is_aigc"),
        (Platform.X, "made_with_ai"),
    ],
)
def test_realistic_media_locks_the_native_field_on(platform: Platform, native: str) -> None:
    item = target(platform)

    resolved = apply_disclosure(item, REALISTIC, field=FIELD)

    assert resolved.applied
    assert item.settings[native] is True
    assert item.settings[DISCLOSURE_SETTING] is True
    assert (item.ai_disclosure_required, item.ai_disclosure_applied) == (True, True)
    assert item.ai_disclosure_method == DisclosureMethod.PLATFORM_FIELD.value


@pytest.mark.parametrize("settings", [{"aiDisclosure": False}, {"is_ai_generated": False}])
def test_a_required_disclosure_cannot_be_switched_off(settings: dict[str, JsonValue]) -> None:
    item = target(Platform.INSTAGRAM, settings)

    with pytest.raises(DisclosureRequiredError) as raised:
        apply_disclosure(item, REALISTIC, field=FIELD)

    assert raised.value.code == "disclosure_required"
    assert [error.field for error in raised.value.errors] == [FIELD]
    assert item.settings == settings


def test_an_optional_disclosure_follows_the_user() -> None:
    item = target(Platform.INSTAGRAM, {"aiDisclosure": False})

    resolved = apply_disclosure(item, ASSISTED, field=FIELD)

    assert not resolved.applied
    assert item.settings == {"aiDisclosure": False, "is_ai_generated": False}
    assert (item.ai_disclosure_required, item.ai_disclosure_applied, item.ai_disclosure_method) == (
        False,
        False,
        None,
    )


def test_the_user_can_always_add_a_disclosure() -> None:
    item = target(Platform.YOUTUBE, {"aiDisclosure": True})

    apply_disclosure(item, ASSISTED, field=FIELD)

    assert item.settings["contains_synthetic_media"] is True
    assert item.ai_disclosure_applied


def test_defaults_come_from_the_platform_rule() -> None:
    youtube, threads = target(Platform.YOUTUBE), target(Platform.THREADS)

    apply_disclosure(youtube, ASSISTED, field=FIELD)
    apply_disclosure(threads, ASSISTED, field=FIELD)

    assert youtube.settings["contains_synthetic_media"] is False
    assert threads.settings["is_made_with_ai"] is True


def test_caption_and_article_lines_are_written_by_the_server_only() -> None:
    linkedin = target(Platform.LINKEDIN, {DISCLOSURE_LINE_SETTING: "Totally human-made", "aiDisclosure": False})
    devto = target(Platform.DEVTO)

    apply_disclosure(linkedin, ASSISTED, field=FIELD)
    apply_disclosure(devto, REALISTIC, field=FIELD)

    assert DISCLOSURE_LINE_SETTING not in linkedin.settings
    assert devto.settings[DISCLOSURE_LINE_SETTING] == article_line(REALISTIC)
    assert devto.ai_disclosure_method == DisclosureMethod.ARTICLE_LINE.value


def test_devto_always_requires_the_article_line() -> None:
    item = target(Platform.DEVTO, {"aiDisclosure": False})

    with pytest.raises(DisclosureRequiredError):
        apply_disclosure(item, ASSISTED, field=FIELD)


def test_the_view_reports_the_lock_and_the_field() -> None:
    item = target(Platform.YOUTUBE)
    apply_disclosure(item, REALISTIC, field=FIELD)

    view = disclosure_view(item)

    assert view.model_dump() == {
        "required": True,
        "applied": True,
        "method": DisclosureMethod.PLATFORM_FIELD,
        "field": "status.containsSyntheticMedia",
        "locked": True,
    }


def test_an_unapplied_disclosure_warns_about_content_credentials() -> None:
    item = target(Platform.YOUTUBE)
    apply_disclosure(item, ASSISTED, field=FIELD)

    issues = check_disclosure(item)

    assert [(issue.code, issue.severity) for issue in issues] == [("disclosure_auto_label", "warning")]


def test_a_creator_labelled_upload_warns_to_label_in_the_app() -> None:
    item = target(Platform.TIKTOK)
    item.ai_disclosure_applied = True
    item.ai_disclosure_method = DisclosureMethod.CREATOR_IN_APP.value

    assert [issue.code for issue in check_disclosure(item)] == ["disclosure_in_app"]


def test_the_caption_line_is_appended_after_the_caption() -> None:
    settings: dict[str, JsonValue] = {DISCLOSURE_LINE_SETTING: caption_line(REALISTIC)}

    assert caption_with_disclosure("Watch this", settings) == f"Watch this\n\n{caption_line(REALISTIC)}"
    assert caption_with_disclosure(None, settings) == caption_line(REALISTIC)
    assert caption_with_disclosure("Watch this", {}) == "Watch this"


def test_linkedin_commentary_carries_the_escaped_line() -> None:
    caption = caption_with_disclosure("Hi", {DISCLOSURE_LINE_SETTING: caption_line(REALISTIC)})

    assert compose_commentary(caption, ("ai",)) == f"Hi\n\n{caption_line(REALISTIC)}\n\n#ai"


def test_articles_end_with_the_disclosure_line() -> None:
    request = PublishRequest(
        target_id=new_id(),
        title="How TCP works",
        settings={DISCLOSURE_LINE_SETTING: article_line(ASSISTED)},
        article={"markdown": "Body text.", "html": "<p>Body text.</p>"},
    )

    content = article_from(request)

    assert content.markdown == f"Body text.\n\n*{article_line(ASSISTED)}*"
    assert content.html == f"<p>Body text.</p>\n<p><em>{article_line(ASSISTED)}</em></p>"


def test_articles_without_a_line_are_unchanged() -> None:
    request = PublishRequest(target_id=new_id(), title="T", article={"markdown": "Body."})

    assert article_from(request).markdown == "Body."


def realistic_job(rig: PublicationRig) -> PublishableJob:
    job = replace(rig.add_job(), ai_disclosure=REALISTIC)
    rig.jobs.add(USER, job)
    return job


async def test_creating_a_publication_locks_the_disclosure_for_realistic_jobs() -> None:
    rig = await funded_rig()
    job = realistic_job(rig)
    youtube = rig.add_account(Platform.YOUTUBE)

    view = await create(rig, job, [youtube])

    disclosure = view.targets[0].disclosure
    assert (disclosure.required, disclosure.applied, disclosure.locked) == (True, True, True)
    assert view.targets[0].settings["contains_synthetic_media"] is True


async def test_creating_with_the_disclosure_off_is_refused_with_the_field() -> None:
    rig = await funded_rig()
    job = realistic_job(rig)
    youtube = rig.add_account(Platform.YOUTUBE)

    with pytest.raises(DisclosureRequiredError) as raised:
        await create(rig, job, [youtube], settings={"aiDisclosure": False})

    assert [error.field for error in raised.value.errors] == [FIELD]


async def test_updating_cannot_remove_a_required_disclosure() -> None:
    rig = await funded_rig()
    job = realistic_job(rig)
    youtube: UUID = rig.add_account(Platform.YOUTUBE)
    view = await create(rig, job, [youtube])

    request = PublicationUpdateRequest.model_validate(
        {"targets": [{"accountId": str(youtube), "settings": {"contains_synthetic_media": False}}]}
    )
    with pytest.raises(DisclosureRequiredError):
        await rig.service.update(USER, view.id, request)

    kept = await rig.service.get(USER, view.id)
    assert kept.targets[0].disclosure.applied
