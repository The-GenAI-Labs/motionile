from datetime import UTC, datetime, timedelta

from motionile.core.events import event_bus
from motionile.core.ratelimit.limiter import RateLimitIdentity
from motionile.core.ratelimit.policies import DEFAULT_POLICIES, RateLimitScope
from motionile.core.tasks.registry import TASK_MODULES
from motionile.modules import integrations
from motionile.modules.auth import SessionsRevokedEverywhere
from motionile.modules.generation import job_settlement_hooks
from motionile.modules.integrations.hooks import HOOK_NAME, SESSIONS_SUBSCRIPTION_NAME
from motionile.modules.integrations.tasks import retention_cutoffs
from motionile.modules.users import UserDeletionRequested, purge_registry

NOW = datetime(2026, 11, 4, tzinfo=UTC)


def test_the_module_registers_its_hooks_once() -> None:
    assert integrations.IntegrationsService is not None
    assert HOOK_NAME in purge_registry.names()
    assert HOOK_NAME in job_settlement_hooks.names()
    names = [subscription.name for subscription in event_bus.subscriptions_for(UserDeletionRequested)]
    assert "integrations.revoke_for_deleted_user" in names
    (revocation,) = [
        subscription
        for subscription in event_bus.subscriptions_for(SessionsRevokedEverywhere)
        if subscription.name == SESSIONS_SUBSCRIPTION_NAME
    ]
    assert revocation.run_as_task is True
    assert "motionile.modules.integrations.tasks" in TASK_MODULES


def test_retention_cutoffs_follow_the_documented_rules() -> None:
    cutoffs = retention_cutoffs(NOW)
    assert cutoffs.refresh_tokens == NOW - timedelta(days=30)
    assert cutoffs.grants == NOW - timedelta(days=90)
    assert cutoffs.api_keys == NOW - timedelta(days=90)
    assert cutoffs.dynamic_clients == NOW - timedelta(days=90)
    assert cutoffs.usage == NOW - timedelta(days=400)


def test_mcp_policies_are_scoped_to_the_principal() -> None:
    policies = {policy.name: policy for policy in DEFAULT_POLICIES}
    for name, limit in (("mcp.submit", 10), ("mcp.read", 600), ("mcp.validate", 60), ("mcp.validate_scenes", 20)):
        (rule,) = policies[name].rules
        assert rule.scope is RateLimitScope.PRINCIPAL
        assert rule.limit == limit
        assert rule.window_seconds == 3600
    assert {rule.scope for rule in policies["oauth.register"].rules} == {RateLimitScope.IP, RateLimitScope.GLOBAL}
    identity = RateLimitIdentity(principal_id="grant:1")
    assert not identity.is_anonymous
    assert identity.subject_for(policies["mcp.read"].rules[0]) == "grant:1"
