import json
from datetime import timedelta
from typing import cast

import pytest
from fastapi import FastAPI
from tests.fakes.publications import InMemoryAdminStore, PublicationRig
from tests.fakes.publishing import USER
from tests.unit.modules.publishing.engine_support import create, funded_rig

from motionile.modules.publishing import (
    publications_router,
    publishing_monitor_router,
    publishing_platforms_router,
)
from motionile.modules.publishing.admin_repository import MonitorFilter
from motionile.modules.publishing.admin_service import AdminPublishingService
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.exceptions import (
    PublicationNotFoundError,
    PublicationTargetNotFoundError,
    TargetNotReprocessableError,
)
from motionile.modules.publishing.providers import ProviderCallError, Stage
from motionile.modules.publishing.publication_events import message_json

FORBIDDEN_FIELDS = {"state", "checkpoints", "checkpoint", "upload", "uploadUrl", "sessionUri"}


def schema_property_names(node: object) -> set[str]:
    names: set[str] = set()
    if isinstance(node, dict):
        mapping = cast("dict[str, object]", node)
        properties = mapping.get("properties")
        if isinstance(properties, dict):
            names.update(str(key) for key in cast("dict[object, object]", properties))
        for value in mapping.values():
            names |= schema_property_names(value)
    elif isinstance(node, list):
        for item in cast("list[object]", node):
            names |= schema_property_names(item)
    return names


def admin_for(rig: PublicationRig) -> AdminPublishingService:
    return AdminPublishingService(
        rig.world.transaction,
        lambda _session: InMemoryAdminStore(rig.world),
        rig.world.publication_store,
        rig.dispatch,
        rig.clock,
        rig.world.record_audit,
    )


def test_no_response_schema_of_the_publication_routes_has_a_state_or_checkpoint_field() -> None:
    app = FastAPI()
    for router in (publications_router, publishing_monitor_router, publishing_platforms_router):
        app.include_router(router, prefix="/v1")

    names = schema_property_names(app.openapi()["components"]["schemas"])

    assert names
    assert not names & FORBIDDEN_FIELDS


async def test_provider_checkpoints_never_leave_through_views_events_the_monitor_or_the_audit_log() -> None:
    rig = await funded_rig((Platform.YOUTUBE,))
    job = rig.add_job()
    account = rig.add_account(Platform.YOUTUBE)
    view = await create(rig, job, [account], aspect="16:9")
    await rig.flow.publish(USER, view.id)
    rig.script.fail_next(Stage.PUBLISH, ProviderCallError("timeout", transport=True))
    await rig.pump()
    target = rig.target(view.targets[0].id)
    assert "fake-session" in json.dumps(target.state)

    shown = (await rig.service.get(USER, view.id)).model_dump_json(by_alias=True)
    admin = admin_for(rig)
    monitored = (await admin.get(view.id)).model_dump_json(by_alias=True)
    listing = await admin.list_publications(MonitorFilter(), None, 10)
    events = " ".join(message_json(message) for message in rig.feed.messages)
    audits = json.dumps([event.metadata for event in rig.world.audits], default=str)

    listed = json.dumps([item.model_dump(mode="json", by_alias=True) for item in listing.items])
    for output in (shown, monitored, listed, events, audits):
        assert "fake-session" not in output
        assert '"state"' not in output
    assert '"lastErrorCode"' in monitored
    assert '"attempts"' in monitored


async def test_the_monitor_filters_failed_and_unknown_publications() -> None:
    rig = await funded_rig((Platform.YOUTUBE,))
    job = rig.add_job()
    account = rig.add_account(Platform.YOUTUBE)
    clean = await create(rig, job, [account], aspect="16:9")
    rig.clock.advance(timedelta(minutes=1))
    troubled = await create(rig, job, [account], aspect="16:9")
    await rig.flow.publish(USER, clean.id)
    await rig.pump()
    await rig.flow.publish(USER, troubled.id)
    rig.script.fail_next(Stage.PUBLISH, ProviderCallError("timeout", transport=True))
    await rig.pump()
    admin = admin_for(rig)

    unknown = await admin.list_publications(MonitorFilter(problem="unknown"), None, 10)
    failed = await admin.list_publications(MonitorFilter(problem="failed"), None, 10)
    everything = await admin.list_publications(MonitorFilter(), None, 1)
    mine = await admin.list_publications(MonitorFilter(user_id=USER, platform="youtube"), None, 10)

    assert [item.id for item in unknown.items] == [troubled.id]
    assert failed.items == []
    assert len(everything.items) == 1
    assert everything.next_cursor is not None
    assert len(mine.items) == 2


async def test_reprocessing_reruns_stuck_targets_and_rechecks_unknown_ones() -> None:
    rig = await funded_rig((Platform.YOUTUBE,))
    job = rig.add_job()
    account = rig.add_account(Platform.YOUTUBE)
    view = await create(rig, job, [account], aspect="16:9")
    await rig.flow.publish(USER, view.id)
    rig.dispatch.queue.clear()
    admin = admin_for(rig)
    target_id = view.targets[0].id

    stuck = await admin.reprocess(target_id, USER)
    assert [item.kind for item in rig.dispatch.queue] == ["run"]
    assert stuck.status.value == "pending"

    rig.dispatch.queue.clear()
    rig.target(target_id).status = "unknown"
    rig.target(target_id).unknown_since = rig.clock.now()
    rig.target(target_id).reconcile_attempts = 2
    again = await admin.reprocess(target_id, USER)
    assert again.reconcile_attempts == 0
    assert [item.kind for item in rig.dispatch.queue] == ["reconcile"]
    assert [event.action for event in rig.world.audits][-1] == "publishing.target_reprocessed"

    rig.target(target_id).status = "failed"
    with pytest.raises(TargetNotReprocessableError):
        await admin.reprocess(target_id, USER)
    with pytest.raises(PublicationTargetNotFoundError):
        await admin.reprocess(view.id, USER)
    with pytest.raises(PublicationNotFoundError):
        await admin.get(target_id)


async def test_statistics_report_success_rate_time_to_publish_and_credits_per_platform() -> None:
    rig = await funded_rig((Platform.YOUTUBE,))
    rig.runtime.credits[Platform.YOUTUBE] = 3
    job = rig.add_job()
    account = rig.add_account(Platform.YOUTUBE)
    first = await create(rig, job, [account], aspect="16:9")
    await rig.flow.publish(USER, first.id)
    await rig.pump()
    second = await create(rig, job, [account], aspect="16:9")
    await rig.flow.publish(USER, second.id)
    rig.script.fail_next(Stage.PUBLISH, ProviderCallError("bad", status_code=400))
    await rig.pump()

    statistics = await admin_for(rig).statistics(30)

    line = statistics.platforms[0]
    assert (line.platform, line.total, line.published, line.failed) == (Platform.YOUTUBE, 2, 1, 1)
    assert line.success_rate == 0.5
    assert line.average_seconds_to_publish == 0.0
    assert line.credits_charged == 3
    assert (statistics.total_targets, statistics.total_credits_charged) == (2, 3)
