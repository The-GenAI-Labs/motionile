from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from motionile.modules.users.schemas import AdminUserDetailResponse

DETAIL: dict[str, object] = {
    "id": uuid4(),
    "name": "Ada",
    "status": "active",
    "locale": "en",
    "avatar_url": None,
    "contacts": [],
    "created_at": datetime(2026, 11, 15, tzinfo=UTC),
    "consent_required": False,
    "notices": [],
    "roles": ["user"],
    "active_session_count": 1,
    "recent_audit": [],
}


@pytest.mark.parametrize("enrolled", [True, False])
def test_the_admin_user_detail_sends_mfa_enrolment_in_camel_case(enrolled: bool) -> None:
    wire = AdminUserDetailResponse.model_validate({**DETAIL, "mfa_enrolled": enrolled}).model_dump(
        mode="json", by_alias=True
    )

    assert wire["mfaEnrolled"] is enrolled
    assert "mfa_enrolled" not in wire


def test_the_admin_user_detail_requires_mfa_enrolment() -> None:
    with pytest.raises(ValidationError):
        AdminUserDetailResponse.model_validate(DETAIL)
