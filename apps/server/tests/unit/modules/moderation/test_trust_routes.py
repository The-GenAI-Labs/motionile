from types import SimpleNamespace

import pytest
from fastapi import APIRouter
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from starlette.requests import Request

from motionile.core.bot.turnstile import FakeTurnstileVerifier, TurnstileFailedError, TurnstileRequiredError
from motionile.core.openapi import operation_id
from motionile.modules.auth import enforce_csrf
from motionile.modules.moderation import moderation_admin_router, reports_router
from motionile.modules.moderation.dependencies import protected_reporter
from motionile.modules.notifications.admin_router import suppressions_admin_router
from motionile.modules.notifications.webhook_router import ses_webhook_router
from motionile.modules.skills import skill_summaries_admin_router
from motionile.modules.support import contact_router, support_admin_router
from motionile.modules.users.router import users_router

EXPECTED: dict[tuple[str, str], tuple[str, int, str]] = {
    ("POST", "/reports"): ("reports_create_report", 202, "rate_limit_reports_create"),
    ("GET", "/admin/moderation/reports"): ("admin_moderation_list_reports", 200, "rate_limit_api_default"),
    ("GET", "/admin/moderation/reports/{report_id}"): ("admin_moderation_get_report", 200, "rate_limit_api_default"),
    ("POST", "/admin/moderation/reports/{report_id}/disable-share-link"): (
        "admin_moderation_disable_share_link",
        200,
        "rate_limit_moderation_write",
    ),
    ("POST", "/admin/moderation/reports/{report_id}/suspend-owner"): (
        "admin_moderation_suspend_owner",
        200,
        "rate_limit_moderation_write",
    ),
    ("POST", "/admin/moderation/reports/{report_id}/apply-limits"): (
        "admin_moderation_apply_limits",
        200,
        "rate_limit_moderation_write",
    ),
    ("POST", "/admin/moderation/reports/{report_id}/dismiss"): (
        "admin_moderation_dismiss_report",
        200,
        "rate_limit_moderation_write",
    ),
    ("POST", "/admin/moderation/users/{user_id}/lift-limits"): (
        "admin_moderation_lift_limits",
        200,
        "rate_limit_moderation_write",
    ),
    ("POST", "/admin/moderation/share-links/{share_link_id}/unblock"): (
        "admin_moderation_unblock_share_link",
        200,
        "rate_limit_moderation_write",
    ),
    ("POST", "/contact"): ("support_create_contact_message", 202, "rate_limit_contact_create"),
    ("GET", "/admin/support/messages"): ("admin_support_list_contact_messages", 200, "rate_limit_api_default"),
    ("GET", "/admin/support/messages/{message_id}"): (
        "admin_support_get_contact_message",
        200,
        "rate_limit_api_default",
    ),
    ("POST", "/admin/support/messages/{message_id}/status"): (
        "admin_support_mark_contact_message",
        200,
        "rate_limit_support_write",
    ),
    ("GET", "/admin/support/suppressions"): ("admin_support_list_suppressions", 200, "rate_limit_api_default"),
    ("POST", "/admin/support/suppressions"): ("admin_support_create_suppression", 201, "rate_limit_moderation_write"),
    ("DELETE", "/admin/support/suppressions/{suppression_id}"): (
        "admin_support_delete_suppression",
        204,
        "rate_limit_moderation_write",
    ),
    ("POST", "/webhooks/ses"): ("webhooks_receive_ses_notification", 200, "rate_limit_webhooks_ses"),
    ("GET", "/admin/skills/{slug}/versions/{version_id}/public-summary"): (
        "admin_skills_get_public_summary",
        200,
        "rate_limit_api_default",
    ),
    ("PATCH", "/admin/skills/{slug}/versions/{version_id}/public-summary"): (
        "admin_skills_review_public_summary",
        200,
        "rate_limit_skills_write",
    ),
    ("GET", "/users/me/consents"): ("users_get_consents", 200, "rate_limit_api_default"),
    ("POST", "/users/me/consents"): ("users_accept_consents", 200, "rate_limit_consents_write"),
}
ROUTERS: tuple[APIRouter, ...] = (
    reports_router,
    moderation_admin_router,
    contact_router,
    support_admin_router,
    suppressions_admin_router,
    ses_webhook_router,
    skill_summaries_admin_router,
    users_router,
)
PUBLIC = frozenset({("POST", "/reports"), ("POST", "/contact"), ("POST", "/webhooks/ses")})


def dependency_calls(dependant: Dependant) -> list[object]:
    calls: list[object] = []
    for sub in dependant.dependencies:
        calls.append(sub.call)
        calls.extend(dependency_calls(sub))
    return calls


def routes() -> dict[tuple[str, str], APIRoute]:
    found: dict[tuple[str, str], APIRoute] = {}
    for route in (item for router in ROUTERS for item in router.routes):
        if isinstance(route, APIRoute) and route.methods is not None:
            for method in route.methods:
                if (method, route.path) in EXPECTED:
                    found[(method, route.path)] = route
    return found


def test_every_trust_route_declares_its_operation_status_and_rate_limit() -> None:
    found = routes()
    assert set(found) == set(EXPECTED)
    for key, route in found.items():
        name, status_code, policy = EXPECTED[key]
        calls = dependency_calls(route.dependant)
        names = {getattr(call, "__name__", "") for call in calls}
        assert operation_id(route) == name, key
        assert route.status_code == status_code, key
        assert route.summary, key
        assert policy in names, key
        assert (enforce_csrf in calls) is (key not in PUBLIC), key


def request_with(headers: dict[str, str]) -> Request:
    app = SimpleNamespace(state=SimpleNamespace(resources=SimpleNamespace(turnstile=FakeTurnstileVerifier())))
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/v1/reports",
        "headers": [(key.lower().encode(), value.encode()) for key, value in headers.items()],
        "client": ("203.0.113.5", 4000),
        "app": app,
    }
    return Request(scope)


async def test_a_signed_out_reporter_needs_a_turnstile_token() -> None:
    with pytest.raises(TurnstileRequiredError):
        await protected_reporter(request_with({}), None)
    with pytest.raises(TurnstileFailedError):
        await protected_reporter(request_with({"X-Turnstile-Token": "fail-token"}), None)

    reporter = await protected_reporter(request_with({"X-Turnstile-Token": "pass-token"}), None)

    assert reporter.user_id is None
    assert reporter.ip == "203.0.113.5"
