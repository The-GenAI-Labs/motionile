import io
import json
from collections.abc import AsyncIterator
from uuid import UUID, uuid4

from httpx import AsyncClient
from PIL import Image
from sqlalchemy import text
from tests.integration.media_support import MediaApi
from tests.integration.test_auth import csrf

from motionile.modules.credits import CreditRef, CreditsService, GrantCommand

ONBOARDING = "/v1/users/me/preferences/onboarding"
AVATAR = "/v1/users/me/avatar"
AVATAR_LIMIT = "uploads.avatar_max_bytes"


def png(size: tuple[int, int] = (64, 64)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, (30, 90, 160)).save(buffer, format="PNG")
    return buffer.getvalue()


async def set_avatar_limit(api: MediaApi, limit: int | None) -> None:
    async with api.database.transaction() as session:
        if limit is None:
            await session.execute(text("DELETE FROM system_settings WHERE key = :key"), {"key": AVATAR_LIMIT})
        else:
            await session.execute(
                text(
                    "INSERT INTO system_settings (key, value, version) VALUES (:key, CAST(:value AS jsonb), 1) "
                    "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"
                ),
                {"key": AVATAR_LIMIT, "value": json.dumps(limit)},
            )
    store = api.resources.redis_store
    await store.delete(store.keys.key("platform.setting", AVATAR_LIMIT))


async def patch(client: AsyncClient, body: dict[str, object]) -> dict[str, object]:
    response = await client.patch(ONBOARDING, json=body, headers=csrf(client))
    assert response.status_code == 200, response.text
    return response.json()


async def grant_promo(api: MediaApi, user_id: UUID, key: str) -> str:
    service = CreditsService(api.resources.clock, api.resources.settings.billing)
    async with api.database.transaction() as session:
        result = await service.grant(session, GrantCommand(user_id, 10, "promo", key))
    return str(result.ledger_id)


async def grant_purchase(api: MediaApi, user_id: UUID) -> str:
    service = CreditsService(api.resources.clock, api.resources.settings.billing)
    async with api.database.transaction() as session:
        result = await service.grant(
            session, GrantCommand(user_id, 10, "purchase", f"purchase:{uuid4()}", ref=CreditRef("payment", uuid4()))
        )
    return str(result.ledger_id)


async def test_the_tour_state_is_stored_on_the_account_and_only_moves_forward(media_api: MediaApi) -> None:
    client = media_api.primary

    initial = (await client.get(ONBOARDING)).json()
    started = await patch(client, {"tourStarted": True})
    async with media_api.database.transaction() as session:
        first_start = (
            await session.execute(
                text("SELECT tour_started_at FROM user_preferences WHERE user_id = :id"), {"id": media_api.primary_id}
            )
        ).scalar_one()
    again = await patch(client, {"tourStarted": True, "tourDismissed": True})
    refused = await client.patch(ONBOARDING, json={"tourStarted": False}, headers=csrf(client))
    empty = await client.patch(ONBOARDING, json={}, headers=csrf(client))

    assert initial == {"tourStarted": False, "tourDismissed": False, "welcomeDismissedFor": None}
    assert started == {"tourStarted": True, "tourDismissed": False, "welcomeDismissedFor": None}
    assert again == {"tourStarted": True, "tourDismissed": True, "welcomeDismissedFor": None}
    assert refused.status_code == 422
    assert empty.status_code == 422
    async with media_api.database.transaction() as session:
        row = (
            await session.execute(
                text("SELECT tour_started_at, tour_dismissed_at FROM user_preferences WHERE user_id = :id"),
                {"id": media_api.primary_id},
            )
        ).one()
    assert row.tour_started_at == first_start
    assert row.tour_dismissed_at is not None


async def refused(client: AsyncClient, entry: str) -> None:
    response = await client.patch(ONBOARDING, json={"welcomeDismissedFor": entry}, headers=csrf(client))
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "welcome_entry_invalid"


async def test_an_admin_promo_grant_can_be_dismissed_and_a_newer_one_replaces_it(media_api: MediaApi) -> None:
    client = media_api.primary
    welcome = await grant_promo(media_api, media_api.primary_id, f"welcome:{media_api.primary_id}")
    campaign = await grant_promo(media_api, media_api.primary_id, f"promo:campaign:{uuid4()}")

    first = await patch(client, {"welcomeDismissedFor": welcome})
    repeated = await patch(client, {"welcomeDismissedFor": welcome, "tourStarted": True})
    newer = await patch(client, {"welcomeDismissedFor": campaign})
    await refused(client, welcome)

    assert first["welcomeDismissedFor"] == welcome
    assert repeated == {"tourStarted": True, "tourDismissed": False, "welcomeDismissedFor": welcome}
    assert newer["welcomeDismissedFor"] == campaign
    assert (await client.get(ONBOARDING)).json()["welcomeDismissedFor"] == campaign


async def test_a_foreign_unrelated_or_random_entry_is_refused(media_api: MediaApi) -> None:
    client = media_api.primary
    foreign = await grant_promo(media_api, media_api.other_id, f"promo:other:{uuid4()}")
    purchase = await grant_purchase(media_api, media_api.primary_id)

    await refused(client, str(uuid4()))
    await refused(client, foreign)
    await refused(client, purchase)

    assert (await client.get(ONBOARDING)).json()["welcomeDismissedFor"] is None


async def test_the_tour_state_is_private_to_each_account(media_api: MediaApi) -> None:
    await patch(media_api.primary, {"tourDismissed": True})

    other = (await media_api.other.get(ONBOARDING)).json()
    anonymous = await media_api.anonymous.get(ONBOARDING)

    assert other == {"tourStarted": False, "tourDismissed": False, "welcomeDismissedFor": None}
    assert anonymous.status_code == 401


async def test_the_onboarding_state_does_not_disturb_the_video_preferences(media_api: MediaApi) -> None:
    client = media_api.primary
    before = (await client.get("/v1/users/me/preferences")).json()

    await patch(client, {"tourStarted": True})

    assert (await client.get("/v1/users/me/preferences")).json() == before


async def test_an_avatar_is_read_through_the_bounded_reader_and_its_cap_comes_from_settings(
    media_api: MediaApi,
) -> None:
    client = media_api.primary
    image = png()

    stored = await client.put(AVATAR, files={"file": ("me.png", image, "image/png")}, headers=csrf(client))
    await set_avatar_limit(media_api, 1024)
    try:
        too_big = await client.put(
            AVATAR, files={"file": ("me.png", png((400, 400)), "image/png")}, headers=csrf(client)
        )
    finally:
        await set_avatar_limit(media_api, None)
    extra = await client.put(
        AVATAR, files={"file": ("me.png", image, "image/png")}, data={"note": "x"}, headers=csrf(client)
    )
    raw = await client.put(AVATAR, content=image, headers={**csrf(client), "content-type": "image/png"})

    assert stored.status_code == 200, stored.text
    assert stored.json()["url"]
    assert too_big.status_code == 413
    assert too_big.json()["code"] == "avatar_too_large"
    assert extra.status_code == 422
    assert raw.status_code == 422


async def test_an_anonymous_avatar_upload_is_refused_before_the_body_is_read(media_api: MediaApi) -> None:
    response = await media_api.anonymous.put(
        AVATAR,
        content=b"x" * (12 * 1024 * 1024),
        headers={"content-type": "multipart/form-data; boundary=x"},
    )

    assert response.status_code in {401, 403}


async def streamed(chunks: list[bytes]) -> AsyncIterator[bytes]:
    for chunk in chunks:
        yield chunk


async def test_a_streamed_avatar_without_a_content_length_is_still_counted(media_api: MediaApi) -> None:
    client = media_api.primary
    boundary = "mo-avatar-boundary"
    head = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="me.png"\r\n'
        "Content-Type: image/png\r\n\r\n"
    ).encode()
    tail = f"\r\n--{boundary}--\r\n".encode()
    filler = [b"\x00" * (256 * 1024)] * 16
    headers = {**csrf(client), "content-type": f"multipart/form-data; boundary={boundary}"}

    accepted = await client.put(AVATAR, content=streamed([head, png(), tail]), headers=headers)
    refused = await client.put(AVATAR, content=streamed([head, png(), *filler, tail]), headers=headers)

    assert "content-length" not in {name.lower() for name in accepted.request.headers}
    assert accepted.status_code == 200, accepted.text
    assert refused.status_code == 413
    assert refused.json()["code"] == "avatar_too_large"
