import json
import logging

import pytest
import structlog

from motionile.core.config import AppEnv, AppSettings, LoggingSettings, LogLevel, Settings
from motionile.core.logging import (
    REDACTED,
    CallbackQueryFilter,
    bind_request_context,
    clear_request_context,
    configure_logging,
    is_sensitive_key,
    redact,
    redact_callback_query,
)


def settings_for(env: AppEnv, level: LogLevel = LogLevel.INFO) -> Settings:
    return Settings(app=AppSettings(env=env), logging=LoggingSettings(level=level))


def test_emits_json_outside_local(capfd: pytest.CaptureFixture[str]) -> None:
    configure_logging(settings_for(AppEnv.CI))

    structlog.get_logger().info("job_started", job_id="abc")

    record = json.loads(capfd.readouterr().out.strip().splitlines()[-1])
    assert record["event"] == "job_started"
    assert record["job_id"] == "abc"
    assert record["level"] == "info"
    assert "timestamp" in record


def test_emits_readable_lines_locally(capfd: pytest.CaptureFixture[str]) -> None:
    configure_logging(settings_for(AppEnv.LOCAL))

    structlog.get_logger().info("server_ready", port=8000)

    assert "server_ready" in capfd.readouterr().out


def test_filters_below_configured_level(capfd: pytest.CaptureFixture[str]) -> None:
    configure_logging(settings_for(AppEnv.CI, LogLevel.WARNING))

    structlog.get_logger().info("hidden_event")

    assert "hidden_event" not in capfd.readouterr().out


def test_redacts_sensitive_fields_in_output(capfd: pytest.CaptureFixture[str]) -> None:
    configure_logging(settings_for(AppEnv.CI))

    structlog.get_logger().info(
        "login",
        password="hunter2",  # noqa: S106
        headers={"Authorization": "Bearer abc", "Accept": "json"},
        otp_code="123456",
    )

    output = capfd.readouterr().out
    assert "hunter2" not in output
    assert "Bearer abc" not in output
    assert "123456" not in output
    assert "json" in output


def test_request_context_is_bound_and_cleared(capfd: pytest.CaptureFixture[str]) -> None:
    configure_logging(settings_for(AppEnv.CI))
    bind_request_context(request_id="req-1", route="/v1/things")

    structlog.get_logger().info("inside")
    clear_request_context()
    structlog.get_logger().info("outside")

    lines = [json.loads(line) for line in capfd.readouterr().out.strip().splitlines()]
    assert lines[-2]["request_id"] == "req-1"
    assert "request_id" not in lines[-1]


@pytest.mark.parametrize(
    "key",
    [
        "Authorization",
        "cookie",
        "Set-Cookie",
        "password",
        "new_password",
        "refresh_token",
        "client_secret",
        "otp",
        "X-CSRF-Token",
        "api_key",
        "aws_access_key_id",
    ],
)
def test_sensitive_keys(key: str) -> None:
    assert is_sensitive_key(key)


@pytest.mark.parametrize("key", ["code", "status", "user_id", "path", "error_code"])
def test_ordinary_keys(key: str) -> None:
    assert not is_sensitive_key(key)


def test_redact_walks_nested_structures() -> None:
    value = {"outer": [{"token": "t", "safe": 1}], "password": "p"}

    assert redact(value) == {"outer": [{"token": REDACTED, "safe": 1}], "password": REDACTED}
    assert redact("plain") == "plain"


def test_exception_logs_never_capture_frame_locals(capfd: pytest.CaptureFixture[str]) -> None:
    configure_logging(settings_for(AppEnv.CI))
    confidential = "sensitive-frame-value-938251"
    try:
        raise RuntimeError("safe failure")
    except RuntimeError:
        structlog.get_logger().exception("test.failure")
    output = capfd.readouterr().out
    assert confidential not in output
    assert "safe failure" in output


def test_payment_payloads_mask_customer_contact_and_instrument_details() -> None:
    payload = {
        "event": "payment.captured",
        "payload": {
            "payment": {
                "entity": {
                    "id": "pay_1",
                    "amount": 100,
                    "email": "asha@example.com",
                    "contact": "+919876543210",
                    "vpa": "asha@upi",
                    "card": {"last4": "1111", "network": "Visa"},
                    "bank": "HDFC",
                    "wallet": "paytm",
                    "acquirer_data": {"rrn": "123"},
                }
            }
        },
    }

    redacted = redact(payload)

    assert redacted == {
        "event": "payment.captured",
        "payload": {
            "payment": {
                "entity": {
                    "id": "pay_1",
                    "amount": 100,
                    "email": REDACTED,
                    "contact": REDACTED,
                    "vpa": REDACTED,
                    "card": REDACTED,
                    "bank": REDACTED,
                    "wallet": REDACTED,
                    "acquirer_data": REDACTED,
                }
            }
        },
    }


@pytest.mark.parametrize("name", ["LiteLLM", "litellm", "langfuse", "httpx", "httpcore"])
def test_chatty_client_libraries_are_capped_at_warning_even_in_debug(name: str) -> None:
    configure_logging(settings_for(AppEnv.CI, LogLevel.DEBUG))

    assert logging.getLogger(name).level == logging.WARNING


ACCESS_FORMAT = '%s - "%s %s HTTP/%s" %d'


@pytest.mark.parametrize(
    "path",
    [
        "/v1/publishing/oauth/youtube/callback",
        "/v1/publishing/oauth/linkedin/callback",
        "/v1/auth/oauth/google/callback",
        "/v1/auth/oauth/microsoft/callback",
    ],
)
def test_callback_query_strings_are_redacted_and_the_route_is_kept(path: str) -> None:
    assert redact_callback_query(f"{path}?code=abc&state=xyz") == f"{path}?{REDACTED}"
    assert redact_callback_query(path) == path


@pytest.mark.parametrize(
    "target",
    [
        "/v1/publishing/accounts?limit=20",
        "/v1/publishing/oauth/youtube/start?x=1",
        "/v1/auth/oauth/google/callback/extra?code=abc",
        "/v1/other/oauth/google/callback?code=abc",
        "/v1/library/items?cursor=abc",
    ],
)
def test_other_query_strings_are_left_alone(target: str) -> None:
    assert redact_callback_query(target) == target


def test_the_uvicorn_access_log_never_prints_an_authorization_code(capfd: pytest.CaptureFixture[str]) -> None:
    configure_logging(settings_for(AppEnv.CI))
    access = logging.getLogger("uvicorn.access")
    access.setLevel(logging.INFO)
    try:
        access.info(
            ACCESS_FORMAT,
            "10.0.0.1:5000",
            "GET",
            "/v1/publishing/oauth/tiktok/callback?code=SECRETCODE&state=STATE1",
            "1.1",
            302,
        )
        access.info(ACCESS_FORMAT, "10.0.0.1:5000", "GET", "/v1/auth/oauth/google/callback?code=OTHERCODE", "1.1", 302)
        access.info(ACCESS_FORMAT, "10.0.0.1:5000", "GET", "/v1/publishing/accounts?limit=20", "1.1", 200)
    finally:
        access.setLevel(logging.WARNING)

    output = capfd.readouterr().out
    assert "SECRETCODE" not in output
    assert "STATE1" not in output
    assert "OTHERCODE" not in output
    assert f"/v1/publishing/oauth/tiktok/callback?{REDACTED}" in output
    assert " 302" in output
    assert "/v1/publishing/accounts?limit=20" in output


def test_configuring_logging_again_keeps_a_single_callback_filter() -> None:
    configure_logging(settings_for(AppEnv.CI))
    configure_logging(settings_for(AppEnv.CI))

    filters = [item for item in logging.getLogger("uvicorn.access").filters if isinstance(item, CallbackQueryFilter)]
    assert len(filters) == 1
