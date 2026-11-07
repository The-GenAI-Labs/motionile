import io
import zipfile

import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from tests.integration.media_support import MediaApi
from tests.integration.test_auth import csrf
from tests.integration.voices_support import VoicesApi, post_sample, put_consent, start_attempt

from motionile.engine.safety.child_safety import callback_signature
from motionile.engine.safety.malware import eicar_test_bytes
from motionile.modules.safety import safety_webhook_router
from motionile.modules.safety.factory import hive_inbox_for

MALWARE_CODE = "upload_malware_detected"
SKILL_MD = (
    "---\nname: eicar-skill\ndescription: Carries a test file.\nmetadata:\n  motionile:\n    layer: visual\n---\n"
    "# Pacing\n\nReveal one term at a time.\n"
)
CORRELATION_ID = "hive-test-correlation-0000000000000000"


def skill_archive() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("eicar-skill/SKILL.md", SKILL_MD)
        archive.writestr("eicar-skill/notes.md", eicar_test_bytes())
    return buffer.getvalue()


def file_part(data: bytes, name: str = "upload.bin") -> dict[str, tuple[str, bytes, str]]:
    return {"file": (name, data, "application/octet-stream")}


def assert_malware(status_code: int, body: dict[str, object]) -> None:
    assert status_code == 422
    assert body["code"] == MALWARE_CODE


@pytest.fixture
def client(media_api: MediaApi) -> AsyncClient:
    return media_api.primary


async def test_an_avatar_carrying_eicar_is_refused(client: AsyncClient) -> None:
    response = await client.put("/v1/users/me/avatar", files=file_part(eicar_test_bytes()), headers=csrf(client))

    assert_malware(response.status_code, response.json())


async def test_a_knowledge_document_carrying_eicar_is_refused(client: AsyncClient) -> None:
    response = await client.post(
        "/v1/knowledge/sources/uploads", files=file_part(eicar_test_bytes(), "notes.txt"), headers=csrf(client)
    )

    assert_malware(response.status_code, response.json())


async def test_a_skill_archive_carrying_eicar_is_refused_on_import_and_validation(client: AsyncClient) -> None:
    for path in ("/v1/skills/import", "/v1/skills/validate"):
        response = await client.post(path, files=file_part(skill_archive(), "skill.zip"), headers=csrf(client))

        assert_malware(response.status_code, response.json())


async def test_voice_uploads_carrying_eicar_are_refused(voices_api: VoicesApi) -> None:
    client = voices_api.media.primary
    started = await start_attempt(client)
    assert started.status_code == 201
    attempt_id = started.json()["attemptId"]

    consent = await put_consent(client, attempt_id, eicar_test_bytes())
    sample = await post_sample(client, attempt_id, eicar_test_bytes())

    assert_malware(consent.status_code, consent.json())
    assert_malware(sample.status_code, sample.json())


async def test_the_hive_callback_accepts_only_signed_pending_deliveries(
    media_api: MediaApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = SecretStr("c" * 48)
    settings = media_api.resources.settings
    safety = settings.safety.model_copy(update={"hive_callback_secret": secret})
    monkeypatch.setattr(media_api.resources, "settings", settings.model_copy(update={"safety": safety}))
    media_api.app.include_router(safety_webhook_router, prefix="/v1")
    client = media_api.anonymous
    signature = callback_signature(secret, CORRELATION_ID)
    path = f"/v1/webhooks/safety/hive/{CORRELATION_ID}/{signature}"

    unsigned = await client.post(f"/v1/webhooks/safety/hive/{CORRELATION_ID}/{'A' * 43}", content=b"{}")
    unexpected = await client.post(path, content=b"{}")

    inbox = hive_inbox_for(media_api.resources)
    await inbox.expect(CORRELATION_ID, 60)
    accepted = await client.post(path, content=b'{"status": []}')
    replayed = await client.post(path, content=b"{}")

    assert unsigned.status_code == 404
    assert unexpected.json() == {"outcome": "ignored"}
    assert accepted.json() == {"outcome": "accepted"}
    assert replayed.json() == {"outcome": "ignored"}
    assert await inbox.receive(CORRELATION_ID, 1.0) == b'{"status": []}'
