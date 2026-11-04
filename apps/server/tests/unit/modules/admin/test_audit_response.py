from datetime import UTC, datetime
from ipaddress import IPv4Address, IPv6Address
from typing import Any, cast
from unittest.mock import Mock

import pytest

from motionile.core.clock import SystemClock
from motionile.core.ids import new_id
from motionile.core.pagination import CursorCodec
from motionile.modules.admin.service import AdminInsightsService
from motionile.modules.audit import AuditLogEntry


def service() -> AdminInsightsService:
    return AdminInsightsService(cast(Any, Mock()), cast(Any, Mock()), SystemClock(), cast(CursorCodec, Mock()))


def entry(ip: object) -> AuditLogEntry:
    return AuditLogEntry(
        id=new_id(),
        actor_user_id=None,
        actor_type="system",
        action="publishing.account_connected",
        target_type="connected_account",
        target_id="1",
        ip=cast(Any, ip),
        user_agent=None,
        request_id=None,
        metadata_={"platform": "devto"},
        created_at=datetime(2026, 11, 3, tzinfo=UTC),
    )


@pytest.mark.parametrize(
    ("stored", "expected"),
    [
        (IPv4Address("203.0.113.9"), "203.0.113.9"),
        (IPv6Address("2001:db8::1"), "2001:db8::1"),
        ("198.51.100.4", "198.51.100.4"),
        (None, None),
    ],
)
def test_the_address_the_driver_returns_is_shown_as_text(stored: object, expected: str | None) -> None:
    response = service().audit_response(entry(stored))

    assert response.ip == expected
