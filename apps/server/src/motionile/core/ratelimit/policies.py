from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum

from motionile.core.config import RateLimitRuleOverride

MINUTE = 60
HOUR = 3600
DAY = 86400
BRAND_RENDER_PREVIEWS_PER_HOUR = 60


class RateLimitScope(StrEnum):
    IP = "ip"
    USER = "user"
    IP_IDENTIFIER = "ip_identifier"
    IDENTIFIER = "identifier"
    SESSION = "session"
    API_KEY = "api_key"
    PRINCIPAL = "principal"
    GLOBAL = "global"


@dataclass(frozen=True)
class RateLimitRule:
    limit: int
    window_seconds: int
    scope: RateLimitScope
    anonymous_only: bool = False


@dataclass(frozen=True)
class RateLimitPolicy:
    name: str
    rules: tuple[RateLimitRule, ...]
    fail_closed: bool = False


DEFAULT_POLICIES: tuple[RateLimitPolicy, ...] = (
    RateLimitPolicy(
        "auth.register",
        (RateLimitRule(3, HOUR, RateLimitScope.IP), RateLimitRule(3, HOUR, RateLimitScope.IDENTIFIER)),
        fail_closed=True,
    ),
    RateLimitPolicy("auth.password.change", (RateLimitRule(5, HOUR, RateLimitScope.USER),), fail_closed=True),
    RateLimitPolicy(
        "auth.login",
        (
            RateLimitRule(5, MINUTE, RateLimitScope.IP_IDENTIFIER),
            RateLimitRule(30, HOUR, RateLimitScope.IP),
        ),
        fail_closed=True,
    ),
    RateLimitPolicy(
        "auth.otp.send",
        (
            RateLimitRule(1, MINUTE, RateLimitScope.IDENTIFIER),
            RateLimitRule(5, HOUR, RateLimitScope.IDENTIFIER),
            RateLimitRule(15, HOUR, RateLimitScope.IP),
        ),
        fail_closed=True,
    ),
    RateLimitPolicy("auth.otp.verify", (RateLimitRule(5, 5 * MINUTE, RateLimitScope.IDENTIFIER),), fail_closed=True),
    RateLimitPolicy("auth.refresh", (RateLimitRule(30, MINUTE, RateLimitScope.SESSION),), fail_closed=True),
    RateLimitPolicy(
        "auth.mfa.verify",
        (RateLimitRule(5, 5 * MINUTE, RateLimitScope.IDENTIFIER), RateLimitRule(30, HOUR, RateLimitScope.IP)),
        fail_closed=True,
    ),
    RateLimitPolicy("auth.mfa.manage", (RateLimitRule(20, HOUR, RateLimitScope.USER),), fail_closed=True),
    RateLimitPolicy(
        "auth.reauthenticate",
        (RateLimitRule(5, 15 * MINUTE, RateLimitScope.USER), RateLimitRule(20, DAY, RateLimitScope.USER)),
        fail_closed=True,
    ),
    RateLimitPolicy(
        "api.default",
        (
            RateLimitRule(120, MINUTE, RateLimitScope.USER),
            RateLimitRule(60, MINUTE, RateLimitScope.IP, anonymous_only=True),
        ),
    ),
    RateLimitPolicy("catalog.read", (RateLimitRule(600, MINUTE, RateLimitScope.IP),)),
    RateLimitPolicy("jobs.create", (RateLimitRule(5, MINUTE, RateLimitScope.USER),)),
    RateLimitPolicy("jobs.write", (RateLimitRule(30, MINUTE, RateLimitScope.USER),)),
    RateLimitPolicy("share.view", (RateLimitRule(120, MINUTE, RateLimitScope.IP),)),
    RateLimitPolicy("share.count", (RateLimitRule(60, MINUTE, RateLimitScope.IP),)),
    RateLimitPolicy("share.manage", (RateLimitRule(30, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("billing.order.create", (RateLimitRule(10, MINUTE, RateLimitScope.USER),)),
    RateLimitPolicy("skills.write", (RateLimitRule(20, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("skills.validate", (RateLimitRule(30, MINUTE, RateLimitScope.USER),)),
    RateLimitPolicy("skills.try", (RateLimitRule(10, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("memory.write", (RateLimitRule(60, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("knowledge.write", (RateLimitRule(30, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("feedback.write", (RateLimitRule(30, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("prompts.write", (RateLimitRule(20, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("media.session", (RateLimitRule(60, MINUTE, RateLimitScope.USER),)),
    RateLimitPolicy("media.upload", (RateLimitRule(20, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("media.search", (RateLimitRule(120, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("render.create", (RateLimitRule(10, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("music.write", (RateLimitRule(20, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("voices.clone", (RateLimitRule(10, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("voices.upload", (RateLimitRule(60, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("publishing.publish", (RateLimitRule(30, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("publishing.write", (RateLimitRule(60, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("publishing.oauth", (RateLimitRule(20, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("publishing.limits", (RateLimitRule(120, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("publishing.generate", (RateLimitRule(120, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("publishing.render", (RateLimitRule(30, MINUTE, RateLimitScope.USER),)),
    RateLimitPolicy(
        "publishing.callbacks",
        (RateLimitRule(120, MINUTE, RateLimitScope.IP), RateLimitRule(3000, MINUTE, RateLimitScope.GLOBAL)),
    ),
    RateLimitPolicy("publishing.callback_status", (RateLimitRule(60, MINUTE, RateLimitScope.IP),)),
    RateLimitPolicy(
        "oauth.register",
        (RateLimitRule(20, HOUR, RateLimitScope.IP), RateLimitRule(500, HOUR, RateLimitScope.GLOBAL)),
        fail_closed=True,
    ),
    RateLimitPolicy(
        "oauth.authorize",
        (RateLimitRule(30, MINUTE, RateLimitScope.IP), RateLimitRule(300, HOUR, RateLimitScope.IP)),
        fail_closed=True,
    ),
    RateLimitPolicy("oauth.token", (RateLimitRule(300, MINUTE, RateLimitScope.IP),), fail_closed=True),
    RateLimitPolicy("oauth.revoke", (RateLimitRule(60, MINUTE, RateLimitScope.IP),), fail_closed=True),
    RateLimitPolicy("oauth.metadata", (RateLimitRule(1200, MINUTE, RateLimitScope.IP),), fail_closed=True),
    RateLimitPolicy("integrations.write", (RateLimitRule(30, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("mcp.submit", (RateLimitRule(10, HOUR, RateLimitScope.PRINCIPAL),)),
    RateLimitPolicy("mcp.read", (RateLimitRule(600, HOUR, RateLimitScope.PRINCIPAL),)),
    RateLimitPolicy("mcp.validate", (RateLimitRule(60, HOUR, RateLimitScope.PRINCIPAL),)),
    RateLimitPolicy("mcp.validate_scenes", (RateLimitRule(20, HOUR, RateLimitScope.PRINCIPAL),)),
    RateLimitPolicy("webhooks.razorpay", (RateLimitRule(600, MINUTE, RateLimitScope.GLOBAL),)),
    RateLimitPolicy("webhooks.hive", (RateLimitRule(600, MINUTE, RateLimitScope.GLOBAL),)),
    RateLimitPolicy(
        "reports.create",
        (RateLimitRule(10, HOUR, RateLimitScope.IP), RateLimitRule(30, DAY, RateLimitScope.USER)),
        fail_closed=True,
    ),
    RateLimitPolicy("contact.create", (RateLimitRule(5, HOUR, RateLimitScope.IP),), fail_closed=True),
    RateLimitPolicy(
        "webhooks.ses",
        (RateLimitRule(300, MINUTE, RateLimitScope.IP), RateLimitRule(1200, MINUTE, RateLimitScope.GLOBAL)),
    ),
    RateLimitPolicy("moderation.write", (RateLimitRule(60, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("support.write", (RateLimitRule(120, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("consents.write", (RateLimitRule(10, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("users.avatar", (RateLimitRule(10, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("brand.write", (RateLimitRule(60, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("brand.logo", (RateLimitRule(10, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("brand.preview", (RateLimitRule(30, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy(
        "brand.render_preview",
        (
            RateLimitRule(10, HOUR, RateLimitScope.USER),
            RateLimitRule(BRAND_RENDER_PREVIEWS_PER_HOUR, HOUR, RateLimitScope.GLOBAL),
        ),
    ),
    RateLimitPolicy("safety.review", (RateLimitRule(600, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("fonts.manage", (RateLimitRule(60, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("runtime_assets.manage", (RateLimitRule(60, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("studio.write", (RateLimitRule(600, MINUTE, RateLimitScope.USER),)),
    RateLimitPolicy("studio.upload", (RateLimitRule(30, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("studio.agent", (RateLimitRule(30, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("studio.export", (RateLimitRule(10, HOUR, RateLimitScope.USER),)),
    RateLimitPolicy("test.limited", (RateLimitRule(3, 10, RateLimitScope.IP),)),
)


class UnknownPolicyError(KeyError):
    def __init__(self, name: str) -> None:
        super().__init__(f"unknown rate-limit policy {name!r}")


def apply_overrides(policy: RateLimitPolicy, overrides: Sequence[RateLimitRuleOverride]) -> RateLimitPolicy:
    if len(overrides) != len(policy.rules):
        message = f"override for {policy.name!r} must list {len(policy.rules)} rules"
        raise ValueError(message)
    rules = tuple(
        replace(rule, limit=override.limit, window_seconds=override.window_seconds)
        for rule, override in zip(policy.rules, overrides, strict=True)
    )
    return replace(policy, rules=rules)


def resolve_policies(overrides: Mapping[str, Sequence[RateLimitRuleOverride]]) -> dict[str, RateLimitPolicy]:
    policies = {policy.name: policy for policy in DEFAULT_POLICIES}
    for name, rules in overrides.items():
        if name not in policies:
            raise UnknownPolicyError(name)
        policies[name] = apply_overrides(policies[name], rules)
    return policies
