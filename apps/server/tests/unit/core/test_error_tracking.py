from collections.abc import Callable
from typing import Any, cast

import pytest
from pydantic import SecretStr, ValidationError
from sentry_sdk.types import Event

from motionile.core import error_tracking
from motionile.core.config import AppEnv, AppSettings, ObservabilitySettings, Settings
from motionile.core.error_tracking import init_error_tracking, scrub_event

DSN = "https://public@o1.ingest.sentry.io/42"
REDACTED = "[REDACTED]"
JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3OCJ9.c2lnbmF0dXJlLXZhbHVl"


def recorder(calls: list[dict[str, Any]]) -> Callable[..., None]:
    def record(**options: Any) -> None:
        calls.append(options)

    return record


def test_events_lose_request_bodies_headers_cookies_users_and_queries() -> None:
    event = cast(
        "Event",
        {
            "user": {"email": "person@example.com"},
            "server_name": "ip-10-0-0-1",
            "request": {
                "url": "https://api.motionile.com/v1/auth/oauth/google/callback?code=secret#frag",
                "method": "GET",
                "headers": {"Authorization": "Bearer abc"},
                "cookies": {"mo_session": "x"},
                "data": {"password": "hunter2"},
                "query_string": "code=secret",
                "env": {"REMOTE_ADDR": "1.2.3.4"},
            },
            "extra": {"token": "abc", "note": f"failed with {JWT}"},
        },
    )

    scrubbed = cast("dict[str, Any]", scrub_event(event, {}))

    assert "user" not in scrubbed
    assert "server_name" not in scrubbed
    assert scrubbed["request"] == {"url": "https://api.motionile.com/v1/auth/oauth/google/callback", "method": "GET"}
    assert scrubbed["extra"]["token"] == REDACTED
    assert JWT not in scrubbed["extra"]["note"]


def test_error_tracking_stays_off_without_a_dsn(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(error_tracking.sentry_sdk, "init", recorder(calls))

    assert init_error_tracking(Settings()) is False
    assert calls == []


def test_error_tracking_starts_private_with_the_release(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(error_tracking.sentry_sdk, "init", recorder(calls))
    settings = Settings(
        app=AppSettings(env=AppEnv.CI),
        observability=ObservabilitySettings(release_version="1.2.3", sentry_dsn=SecretStr(DSN)),
    )

    assert init_error_tracking(settings) is True

    [options] = calls
    assert options["dsn"] == DSN
    assert (options["environment"], options["release"]) == ("ci", "1.2.3")
    assert options["send_default_pii"] is False
    assert options["include_local_variables"] is False
    assert options["max_request_body_size"] == "never"
    assert options["traces_sample_rate"] == 0
    assert options["before_send"] is scrub_event


@pytest.mark.parametrize(
    "dsn", ["http://public@o1.ingest.sentry.io/42", "https://o1.ingest.sentry.io/42", "https://key@host"]
)
def test_dsns_must_be_https_with_a_key_and_project(dsn: str) -> None:
    with pytest.raises(ValidationError):
        ObservabilitySettings(sentry_dsn=SecretStr(dsn))


def test_release_versions_default_for_development_and_reject_shell_characters() -> None:
    assert ObservabilitySettings().release_version == "0.0.0-dev"
    assert ObservabilitySettings(release_version="v1.4.0").release_version == "v1.4.0"
    with pytest.raises(ValidationError):
        ObservabilitySettings(release_version="1.0; rm -rf /")


def test_the_settings_read_the_observability_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RELEASE_VERSION", "v2.0.1")
    monkeypatch.setenv("METRICS_EMF_ENABLED", "true")
    monkeypatch.setenv("SENTRY_DSN", DSN)
    monkeypatch.setenv("SENTRY_TRACES_SAMPLE_RATE", "0.1")

    settings = ObservabilitySettings()

    assert (settings.release_version, settings.metrics_emf_enabled) == ("v2.0.1", True)
    assert settings.error_tracking_enabled
    assert settings.sentry_traces_sample_rate == 0.1
