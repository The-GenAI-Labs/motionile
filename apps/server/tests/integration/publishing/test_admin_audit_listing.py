from ipaddress import IPv4Address, IPv6Address
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from tests.fakes.platform_callbacks import payload_for, sign_request
from tests.fakes.platforms.meta import APP_SECRET
from tests.integration.publishing.conftest import PublishingApi
from tests.integration.test_auth import csrf

from motionile.modules.access import grant_role_by_key, invalidate_user_access
from motionile.modules.audit import ActorType, AuditContext, AuditEvent, record
from motionile.modules.publishing.domain import Platform

AUDIT = "/v1/admin/audit"
FORM = {"content-type": "application/x-www-form-urlencoded"}
META_USER = "fb-user-1"


@pytest.fixture
async def auditor(api: PublishingApi) -> AsyncClient:
    resources = api.rig.resources
    async with resources.database.transaction() as session:
        await grant_role_by_key(session, resources.redis_store, api.other_id, "super_admin")
    await invalidate_user_access(resources.redis_store, api.other_id)
    return api.other


async def store(api: PublishingApi, event: AuditEvent, context: AuditContext | None) -> UUID:
    async with api.rig.database.transaction() as session:
        return await record(session, event, context)


async def listed(auditor: AsyncClient, **query: str) -> list[dict[str, Any]]:
    response = await auditor.get(AUDIT, params={"limit": "100", **query})
    assert response.status_code == 200, response.text
    return list(response.json()["items"])


async def test_publishing_entries_recorded_with_a_request_context_are_listed_with_a_textual_address(
    api: PublishingApi, auditor: AsyncClient
) -> None:
    account_id = UUID(int=76)
    publication_id = UUID(int=77)
    context = AuditContext(ip=IPv4Address("203.0.113.9"), user_agent="Mozilla/5.0 (test)", request_id="req-1")
    events = [
        AuditEvent(
            action="publishing.account_connected",
            actor_type=ActorType.USER,
            actor_user_id=api.primary_id,
            target_type="connected_account",
            target_id=str(account_id),
            metadata={"platform": "devto", "variant": "default"},
        ),
        AuditEvent(
            action="publication.created",
            actor_type=ActorType.USER,
            actor_user_id=api.primary_id,
            target_type="publication",
            target_id=str(publication_id),
            metadata={"targets": 2, "platforms": ["devto", "x"], "nested": {"scheduled": None, "credits": 12}},
        ),
        AuditEvent(
            action="publication.published",
            actor_type=ActorType.USER,
            actor_user_id=api.primary_id,
            target_type="publication",
            target_id=str(publication_id),
            metadata={"completed": 1, "failed": 0},
        ),
    ]
    for event in events:
        await store(api, event, context)

    for event in events:
        items = await listed(auditor, action=event.action, actorUserId=str(api.primary_id))
        entries = [item for item in items if item["targetId"] in {event.target_id}]
        assert len(entries) == 1
        assert entries[0]["ip"] == "203.0.113.9"
        assert entries[0]["userAgent"] == "Mozilla/5.0 (test)"
        assert entries[0]["requestId"] == "req-1"
        assert entries[0]["metadata"] == event.metadata


async def test_an_ipv6_address_a_missing_context_and_a_long_metadata_value_are_listed(
    api: PublishingApi, auditor: AsyncClient
) -> None:
    long_text = "x" * 20_000
    await store(
        api,
        AuditEvent(
            action="publishing.account_connected",
            actor_type=ActorType.USER,
            actor_user_id=api.primary_id,
            target_type="connected_account",
            target_id="v6",
            metadata={"note": long_text},
        ),
        AuditContext(ip=IPv6Address("2001:db8::1")),
    )
    await store(
        api,
        AuditEvent(
            action="publishing.account_connected",
            actor_type=ActorType.USER,
            actor_user_id=api.primary_id,
            target_type="connected_account",
            target_id="bare",
        ),
        None,
    )

    items = await listed(auditor, action="publishing.account_connected", actorUserId=str(api.primary_id))

    by_target = {item["targetId"]: item for item in items}
    assert by_target["v6"]["ip"] == "2001:db8::1"
    assert by_target["bare"]["ip"] is None
    assert by_target["bare"]["userAgent"] is None


async def test_entries_written_by_real_requests_are_listed_and_readable_one_by_one(
    api: PublishingApi, auditor: AsyncClient
) -> None:
    account = await api.rig.connect(Platform.DEVTO, user_id=api.primary_id)

    removed = await api.primary.delete(f"/v1/publishing/accounts/{account.id}", headers=csrf(api.primary))
    assert removed.status_code == 204, removed.text

    items = await listed(auditor, action="publishing.account_disconnected", actorUserId=str(api.primary_id))
    assert [item["targetId"] for item in items] == [str(account.id)]
    assert items[0]["ip"] is not None
    single = await auditor.get(f"{AUDIT}/{items[0]['id']}")
    assert single.status_code == 200, single.text
    assert single.json()["ip"] == items[0]["ip"]


async def test_a_platform_data_deletion_request_is_listed_with_its_source(
    api: PublishingApi, auditor: AsyncClient
) -> None:
    await api.rig.connect(Platform.FACEBOOK, user_id=api.primary_id)
    payload = payload_for(META_USER, issued_at=int(api.clock.now().timestamp()))
    body = urlencode({"signed_request": sign_request(payload, SecretStr(APP_SECRET))})
    deletion = await api.anonymous.post("/v1/publishing/callbacks/meta/data-deletion", content=body, headers=FORM)
    assert deletion.status_code == 200, deletion.text

    items = await listed(auditor, action="publishing.data_deletion_requested")

    assert [item["targetId"] for item in items] == [deletion.json()["confirmation_code"]]
    assert items[0]["metadata"] == {"source": "meta", "accountsRemoved": 1}
    assert items[0]["actorUserId"] is None
