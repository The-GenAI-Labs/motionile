import pytest

from motionile.core.config import RateLimitRuleOverride
from motionile.core.ratelimit.policies import (
    DAY,
    DEFAULT_POLICIES,
    HOUR,
    MINUTE,
    RateLimitScope,
    UnknownPolicyError,
    resolve_policies,
)

CONTEXT_POLICIES = {
    "auth.login": [(5, MINUTE, RateLimitScope.IP_IDENTIFIER), (30, HOUR, RateLimitScope.IP)],
    "auth.otp.send": [
        (1, MINUTE, RateLimitScope.IDENTIFIER),
        (5, HOUR, RateLimitScope.IDENTIFIER),
        (15, HOUR, RateLimitScope.IP),
    ],
    "auth.otp.verify": [(5, 5 * MINUTE, RateLimitScope.IDENTIFIER)],
    "auth.refresh": [(30, MINUTE, RateLimitScope.SESSION)],
    "auth.mfa.verify": [(5, 5 * MINUTE, RateLimitScope.IDENTIFIER), (30, HOUR, RateLimitScope.IP)],
    "auth.mfa.manage": [(20, HOUR, RateLimitScope.USER)],
    "auth.reauthenticate": [(5, 15 * MINUTE, RateLimitScope.USER), (20, DAY, RateLimitScope.USER)],
    "api.default": [(120, MINUTE, RateLimitScope.USER), (60, MINUTE, RateLimitScope.IP)],
    "catalog.read": [(600, MINUTE, RateLimitScope.IP)],
    "jobs.create": [(5, MINUTE, RateLimitScope.USER)],
    "jobs.write": [(30, MINUTE, RateLimitScope.USER)],
    "share.view": [(120, MINUTE, RateLimitScope.IP)],
    "share.count": [(60, MINUTE, RateLimitScope.IP)],
    "share.manage": [(30, HOUR, RateLimitScope.USER)],
    "billing.order.create": [(10, MINUTE, RateLimitScope.USER)],
    "skills.write": [(20, HOUR, RateLimitScope.USER)],
    "skills.validate": [(30, MINUTE, RateLimitScope.USER)],
    "skills.try": [(10, HOUR, RateLimitScope.USER)],
    "memory.write": [(60, HOUR, RateLimitScope.USER)],
    "knowledge.write": [(30, HOUR, RateLimitScope.USER)],
    "feedback.write": [(30, HOUR, RateLimitScope.USER)],
    "prompts.write": [(20, HOUR, RateLimitScope.USER)],
    "publishing.publish": [(30, HOUR, RateLimitScope.USER)],
    "publishing.write": [(60, HOUR, RateLimitScope.USER)],
    "publishing.oauth": [(20, HOUR, RateLimitScope.USER)],
    "publishing.limits": [(120, HOUR, RateLimitScope.USER)],
    "publishing.generate": [(120, HOUR, RateLimitScope.USER)],
    "publishing.render": [(30, MINUTE, RateLimitScope.USER)],
    "publishing.callbacks": [(120, MINUTE, RateLimitScope.IP), (3000, MINUTE, RateLimitScope.GLOBAL)],
    "publishing.callback_status": [(60, MINUTE, RateLimitScope.IP)],
    "oauth.register": [(20, HOUR, RateLimitScope.IP), (500, HOUR, RateLimitScope.GLOBAL)],
    "oauth.authorize": [(30, MINUTE, RateLimitScope.IP), (300, HOUR, RateLimitScope.IP)],
    "oauth.token": [(300, MINUTE, RateLimitScope.IP)],
    "oauth.revoke": [(60, MINUTE, RateLimitScope.IP)],
    "oauth.metadata": [(1200, MINUTE, RateLimitScope.IP)],
    "integrations.write": [(30, HOUR, RateLimitScope.USER)],
    "mcp.submit": [(10, HOUR, RateLimitScope.PRINCIPAL)],
    "mcp.read": [(600, HOUR, RateLimitScope.PRINCIPAL)],
    "mcp.validate": [(60, HOUR, RateLimitScope.PRINCIPAL)],
    "mcp.validate_scenes": [(20, HOUR, RateLimitScope.PRINCIPAL)],
    "webhooks.razorpay": [(600, MINUTE, RateLimitScope.GLOBAL)],
}


@pytest.mark.parametrize(("name", "expected"), CONTEXT_POLICIES.items())
def test_defines_every_policy_from_the_context(name: str, expected: list[tuple[int, int, RateLimitScope]]) -> None:
    policy = resolve_policies({})[name]

    assert [(rule.limit, rule.window_seconds, rule.scope) for rule in policy.rules] == expected


FAIL_CLOSED_PREFIXES = ("auth.", "oauth.")
FAIL_CLOSED_FORMS = frozenset({"contact.create", "reports.create"})


def test_auth_oauth_and_public_form_policies_fail_closed_and_others_fail_open() -> None:
    for policy in DEFAULT_POLICIES:
        expected = policy.name.startswith(FAIL_CLOSED_PREFIXES) or policy.name in FAIL_CLOSED_FORMS
        assert policy.fail_closed == expected, policy.name


def test_default_policy_applies_ip_limit_only_to_anonymous_callers() -> None:
    rules = resolve_policies({})["api.default"].rules

    assert [rule.anonymous_only for rule in rules] == [False, True]


def test_overrides_replace_limits_and_keep_scopes() -> None:
    policies = resolve_policies({"jobs.create": [RateLimitRuleOverride(limit=50, window_seconds=10)]})

    rule = policies["jobs.create"].rules[0]
    assert (rule.limit, rule.window_seconds, rule.scope) == (50, 10, RateLimitScope.USER)


def test_override_for_unknown_policy_is_rejected() -> None:
    with pytest.raises(UnknownPolicyError):
        resolve_policies({"nope": [RateLimitRuleOverride(limit=1, window_seconds=1)]})


def test_override_must_match_rule_count() -> None:
    with pytest.raises(ValueError, match="must list 2 rules"):
        resolve_policies({"auth.login": [RateLimitRuleOverride(limit=1, window_seconds=1)]})
