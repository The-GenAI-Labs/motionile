import io
from collections.abc import AsyncIterator

import pytest
from httpx import AsyncClient
from PIL import Image, ImageDraw
from sqlalchemy import text
from tests.integration.media_support import MediaApi
from tests.integration.test_auth import csrf

from motionile.modules.brand import SqlBrandFontRepository, manifest_path, parse_manifest, seed_rows

BASE = "/v1/brand-profiles"
SCRIPTED_SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1" onload="alert(1)"><rect width="1" height="1"/></svg>'
)


def logo_png() -> bytes:
    image = Image.new("RGBA", (240, 120), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 143, 119), fill=(230, 60, 40, 255))
    draw.rectangle((144, 0, 239, 119), fill=(30, 90, 200, 255))
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


@pytest.fixture
async def brand_api(media_api: MediaApi) -> AsyncIterator[MediaApi]:
    async with media_api.database.transaction() as session:
        fonts = SqlBrandFontRepository(session)
        for row in seed_rows(parse_manifest(manifest_path().read_text(encoding="utf-8"))):
            await fonts.upsert(row)
    yield media_api
    async with media_api.database.transaction() as session:
        await session.execute(
            text("DELETE FROM brand_profiles WHERE user_id = ANY(:users)"),
            {"users": [media_api.primary_id, media_api.other_id]},
        )


async def create(client: AsyncClient, name: str = "Acme") -> dict[str, object]:
    response = await client.post(BASE, json={"name": name, "niche": "Developer tools"}, headers=csrf(client))
    assert response.status_code == 201, response.text
    body: dict[str, object] = response.json()
    return body


async def test_a_profile_is_created_listed_edited_and_deleted(brand_api: MediaApi) -> None:
    client = brand_api.primary
    profile = await create(client)
    assert profile["isDefault"] is True
    listed = await client.get(BASE)
    assert [item["id"] for item in listed.json()["items"]] == [profile["id"]]
    edited = await client.patch(
        f"{BASE}/{profile['id']}", json={"headingFont": "poppins", "bannedWords": ["cheap"]}, headers=csrf(client)
    )
    assert edited.status_code == 200
    assert edited.json()["headingFont"] == "poppins"
    deleted = await client.delete(f"{BASE}/{profile['id']}", headers=csrf(client))
    assert deleted.status_code == 204
    assert (await client.get(f"{BASE}/{profile['id']}")).status_code == 404


async def test_another_user_cannot_read_or_change_a_profile(brand_api: MediaApi) -> None:
    profile = await create(brand_api.primary)
    other = brand_api.other
    assert (await other.get(f"{BASE}/{profile['id']}")).json()["code"] == "brand_profile_not_found"
    patched = await other.patch(f"{BASE}/{profile['id']}", json={"niche": "x"}, headers=csrf(other))
    assert patched.status_code == 404
    assert (await other.delete(f"{BASE}/{profile['id']}", headers=csrf(other))).status_code == 404
    assert (await brand_api.anonymous.get(BASE)).status_code == 401


async def test_writes_need_the_csrf_header(brand_api: MediaApi) -> None:
    response = await brand_api.primary.post(BASE, json={"name": "No token"})
    assert response.status_code == 403


async def test_a_png_logo_is_stored_privately_and_drives_a_palette_suggestion(brand_api: MediaApi) -> None:
    client = brand_api.primary
    profile = await create(client)
    uploaded = await client.put(
        f"{BASE}/{profile['id']}/logo", files={"file": ("logo.png", logo_png(), "image/png")}, headers=csrf(client)
    )
    assert uploaded.status_code == 200, uploaded.text
    logo = uploaded.json()["logo"]
    assert logo["format"] == "png"
    assert f"brand/u/{brand_api.primary_id}/" in logo["url"]
    suggestion = await client.post(f"{BASE}/{profile['id']}/palette-suggestion", headers=csrf(client))
    assert suggestion.status_code == 200
    assert suggestion.json()["report"]["passes"] is True


async def test_an_svg_with_script_is_refused(brand_api: MediaApi) -> None:
    client = brand_api.primary
    profile = await create(client)
    response = await client.put(
        f"{BASE}/{profile['id']}/logo",
        files={"file": ("logo.svg", SCRIPTED_SVG, "image/svg+xml")},
        headers=csrf(client),
    )
    assert response.status_code == 422
    assert response.json()["code"] == "svg_unsafe"


async def test_the_font_library_and_palette_check_are_available(brand_api: MediaApi) -> None:
    client = brand_api.primary
    fonts = await client.get("/v1/brand/fonts")
    assert fonts.status_code == 200
    assert "roboto-slab" in {font["key"] for font in fonts.json()["items"]}
    check = await client.post(
        f"{BASE}/palette-check",
        json={
            "palette": {
                "background": "#FFFFFF",
                "surface": "#FFFFFF",
                "text": "#999999",
                "mutedText": "#999999",
                "accent": "#999999",
                "secondary": "#999999",
            }
        },
        headers=csrf(client),
    )
    assert check.status_code == 200
    assert check.json()["passes"] is False


async def test_font_administration_needs_the_permission(brand_api: MediaApi) -> None:
    other = brand_api.other
    denied = await other.patch("/v1/admin/brand/fonts/oswald", json={"isEnabled": False}, headers=csrf(other))
    assert denied.status_code == 403
    await brand_api.grant_permissions(brand_api.other_id, "brand_fonts", "brand.fonts.manage")
    changed = await other.patch("/v1/admin/brand/fonts/oswald", json={"isEnabled": False}, headers=csrf(other))
    assert changed.status_code == 200
    assert changed.json()["isEnabled"] is False
    reserved = await other.patch(
        "/v1/admin/brand/fonts/oswald", json={"isEnabled": True, "reservedFontName": "Oswald"}, headers=csrf(other)
    )
    assert reserved.json()["code"] == "font_reserved_name"
    restored = await other.patch("/v1/admin/brand/fonts/oswald", json={"isEnabled": True}, headers=csrf(other))
    assert restored.status_code == 200


async def test_a_preview_is_accepted_once_per_version_and_only_for_the_owner(brand_api: MediaApi) -> None:
    client = brand_api.primary
    created = await client.post(
        BASE, json={"name": "Preview", "endCard": {"enabled": True, "ctaText": "Try it"}}, headers=csrf(client)
    )
    assert created.status_code == 201, created.text
    url = f"{BASE}/{created.json()['id']}/preview"
    first = await client.post(url, headers=csrf(client))
    assert first.status_code == 202, first.text
    assert first.json()["status"] == "pending"
    again = await client.post(url, headers=csrf(client))
    assert again.json()["previewId"] == first.json()["previewId"]
    polled = await client.get(url)
    assert polled.status_code == 200
    assert polled.json()["stills"] == []
    other = brand_api.other
    assert (await other.post(url, headers=csrf(other))).status_code == 404
    assert (await other.get(url)).status_code == 404
    assert (await client.post(url)).status_code == 403
