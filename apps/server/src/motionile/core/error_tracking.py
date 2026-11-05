from typing import cast

import sentry_sdk
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.starlette import StarletteIntegration
from sentry_sdk.types import Event, Hint

from motionile.core.config import Settings
from motionile.core.logging import redact, scrub_value

REMOVED_REQUEST_FIELDS = ("cookies", "headers", "data", "query_string", "env")
REMOVED_EVENT_FIELDS = ("user", "server_name")


def without_query(url: str) -> str:
    return url.split("?", 1)[0].split("#", 1)[0]


def scrub_event(event: Event, _: Hint) -> Event | None:
    payload: dict[str, object] = dict(event)
    for name in REMOVED_EVENT_FIELDS:
        payload.pop(name, None)
    request = payload.get("request")
    if isinstance(request, dict):
        fields = cast("dict[str, object]", request)
        for name in REMOVED_REQUEST_FIELDS:
            fields.pop(name, None)
        url = fields.get("url")
        if isinstance(url, str):
            fields["url"] = without_query(url)
    return cast("Event", redact(scrub_value(payload)))


def init_error_tracking(settings: Settings) -> bool:
    observability = settings.observability
    if observability.sentry_dsn is None:
        return False
    sentry_sdk.init(
        dsn=observability.sentry_dsn.get_secret_value(),
        environment=settings.app.env.value,
        release=observability.release_version,
        send_default_pii=False,
        include_local_variables=False,
        max_request_body_size="never",
        traces_sample_rate=observability.sentry_traces_sample_rate,
        before_send=scrub_event,
        integrations=[
            StarletteIntegration(transaction_style="endpoint"),
            FastApiIntegration(transaction_style="endpoint"),
        ],
    )
    return True


def report_exception(error: BaseException) -> None:
    sentry_sdk.capture_exception(error)
