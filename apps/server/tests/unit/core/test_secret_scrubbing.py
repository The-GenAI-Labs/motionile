import json
from typing import cast

import pytest
import structlog
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.publishing import USER, make_harness

from motionile.core.config import AppEnv, AppSettings, Settings
from motionile.core.logging import REDACTED, configure_logging, scrub_text, scrub_value
from motionile.modules.audit import ActorType, AuditEvent, AuditLogEntry, record
from motionile.modules.publishing import Platform
from motionile.modules.publishing.exceptions import ConnectionRejectedError
from motionile.modules.publishing.providers import AccountIdentity, ErrorClassification, ProviderCallError, Stage

GOOGLE_ACCESS = "ya29.a0AfH6SMBx-very-secret-access-token-0123456789"
GOOGLE_REFRESH = "1//0gRefreshTokenValueThatMustNeverLeak0123456789"
META_CREDENTIAL = "EAAGm0PX4ZCpsBAKexampleMetaUserAccessToken0123456789abcdef"
LINKEDIN_CREDENTIAL = "AQXdSP_W41_UPs5ioT_t8HESyODB4FqbkJ8LrV_5mff4gPODzOYR5LGA0123456789abcdef"
TIKTOK_CREDENTIAL = "act.example12345Abcde67890Fghij1234567890Klmno"
JWT_CREDENTIAL = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"
BEARER = "Bearer abcdefgh12345678"
VENDOR_KEY = "sk-live-abcdefghijklmnopqrstuvwxyz012345"
ALL_TOKENS = (
    GOOGLE_ACCESS,
    GOOGLE_REFRESH,
    META_CREDENTIAL,
    LINKEDIN_CREDENTIAL,
    TIKTOK_CREDENTIAL,
    JWT_CREDENTIAL,
    VENDOR_KEY,
)


@pytest.mark.parametrize("token", ALL_TOKENS)
def test_token_shaped_values_are_scrubbed_from_text(token: str) -> None:
    scrubbed = scrub_text(f"upstream said {token} and nothing else")

    assert token not in scrubbed
    assert REDACTED in scrubbed
    assert scrubbed.startswith("upstream said")


def test_authorization_headers_and_assignments_are_scrubbed() -> None:
    text = f"Authorization: {BEARER}; access_token=secretvalue12345; refresh_token: 'abcdefgh1234'"

    scrubbed = scrub_text(text)

    assert "abcdefgh12345678" not in scrubbed
    assert "secretvalue12345" not in scrubbed
    assert "abcdefgh1234" not in scrubbed
    assert "access_token=" in scrubbed


def test_ordinary_text_is_left_alone() -> None:
    text = "Published 3 videos to youtube in 120 ms for account 01939a5e-0000-7000-8000-0000000000d1"

    assert scrub_text(text) == text


def test_nested_structures_are_scrubbed_but_other_values_pass_through() -> None:
    value = {"a": [GOOGLE_ACCESS, {"b": META_CREDENTIAL}], "c": (TIKTOK_CREDENTIAL,), "d": 5, "e": None}

    scrubbed = json.dumps(scrub_value(value))

    assert not any(token in scrubbed for token in (GOOGLE_ACCESS, META_CREDENTIAL, TIKTOK_CREDENTIAL))
    assert '"d": 5' in scrubbed


def output_of(capfd: pytest.CaptureFixture[str]) -> str:
    return capfd.readouterr().out


def test_structlog_output_never_contains_tokens_in_messages_fields_or_exceptions(
    capfd: pytest.CaptureFixture[str],
) -> None:
    configure_logging(Settings(app=AppSettings(env=AppEnv.CI)))
    logger = structlog.get_logger("publishing")

    logger.info(f"publishing with {GOOGLE_ACCESS}", platform="youtube", note=META_CREDENTIAL)
    logger.warning("nested", detail={"upstream": [LINKEDIN_CREDENTIAL]}, access_token=GOOGLE_REFRESH)
    try:
        raise RuntimeError(f"platform refused {TIKTOK_CREDENTIAL} for {JWT_CREDENTIAL}")
    except RuntimeError:
        logger.exception("publish_failed", platform="tiktok")

    output = output_of(capfd)
    for token in ALL_TOKENS:
        assert token not in output
    lines = [json.loads(line) for line in output.strip().splitlines()]
    assert lines[0]["platform"] == "youtube"
    assert lines[-1]["event"] == "publish_failed"
    assert "RuntimeError" in output


def test_provider_error_messages_are_scrubbed_before_they_reach_a_user_or_a_log() -> None:
    classified = ErrorClassification().classify(
        ProviderCallError(f"The token {GOOGLE_ACCESS} is invalid", status_code=401)
    )

    assert GOOGLE_ACCESS not in classified.message
    assert REDACTED in classified.message


class RecordingSession:
    def __init__(self) -> None:
        self.added: list[object] = []

    def add(self, entry: object) -> None:
        self.added.append(entry)

    async def flush(self) -> None:
        return None


async def test_audit_metadata_is_scrubbed_by_key_and_by_value() -> None:
    session = RecordingSession()
    event = AuditEvent(
        action="publishing.account_connected",
        actor_type=ActorType.USER,
        actor_user_id=USER,
        metadata={
            "access_token": GOOGLE_ACCESS,
            "note": f"saw {META_CREDENTIAL}",
            "items": [LINKEDIN_CREDENTIAL],
            "n": 1,
        },
    )

    await record(cast("AsyncSession", session), event)

    stored = json.dumps(cast("AuditLogEntry", session.added[0]).metadata_)
    for token in (GOOGLE_ACCESS, META_CREDENTIAL, LINKEDIN_CREDENTIAL):
        assert token not in stored
    assert '"n": 1' in stored


async def test_a_connection_flow_leaks_no_credential_into_logs_audit_events_responses_or_errors(
    capfd: pytest.CaptureFixture[str],
) -> None:
    configure_logging(Settings(app=AppSettings(env=AppEnv.CI)))
    harness = make_harness()
    harness.script.identities = [AccountIdentity("channel-1", handle="@motion")]
    harness.script.fail_next(Stage.CONNECT, ProviderCallError(f"bad key {GOOGLE_ACCESS}", status_code=400))
    key_value = "devto-api-key-0123456789abcdef"

    with pytest.raises(ConnectionRejectedError) as rejected:
        await harness.service.connect_with_key(USER, Platform.DEVTO, {"api_key": key_value})
    view = await harness.service.connect_with_key(USER, Platform.DEVTO, {"api_key": key_value})
    await harness.service.validate_account(USER, view.id)
    await harness.service.disconnect_account(USER, view.id)

    surfaces = [
        capfd.readouterr().out,
        str(rejected.value),
        rejected.value.detail or "",
        json.dumps([event.metadata for event in harness.world.audits], default=str),
        json.dumps(view.model_dump(mode="json", by_alias=True)),
        repr(harness.world.events),
    ]
    for surface in surfaces:
        assert key_value not in surface
        assert GOOGLE_ACCESS not in surface
        assert "fake-access" not in surface
