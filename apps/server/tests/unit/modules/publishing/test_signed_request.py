import hmac
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import SecretStr
from tests.fakes.platform_callbacks import ASID, META_SECRET, THREADS_SECRET, b64url, payload_for, sign_request

from motionile.modules.publishing import signed_request
from motionile.modules.publishing.signed_request import (
    MAX_SIGNED_REQUEST_CHARS,
    SignedRequestError,
    VerifiedRequest,
    verify_signed_request,
)

NOW = datetime(2026, 11, 2, 12, 0, tzinfo=UTC)
SECRETS = [META_SECRET]


def verify(value: str, secrets: list[SecretStr] | None = None) -> VerifiedRequest:
    return verify_signed_request(
        value, secrets if secrets is not None else SECRETS, now=NOW, max_age=timedelta(hours=1)
    )


def reason_of(value: str, secrets: list[SecretStr] | None = None) -> str:
    with pytest.raises(SignedRequestError) as raised:
        verify(value, secrets)
    return raised.value.reason


def test_a_correctly_signed_request_yields_the_user_and_the_issue_time() -> None:
    verified = verify(sign_request(payload_for(issued_at=int(NOW.timestamp()) - 30), META_SECRET))

    assert verified.user_id == ASID
    assert verified.issued_at == NOW - timedelta(seconds=30)
    assert verified.secret_index == 0


def test_numeric_user_ids_are_accepted() -> None:
    value = sign_request({**payload_for(issued_at=int(NOW.timestamp())), "user_id": 4242}, META_SECRET)

    assert verify(value).user_id == "4242"


def test_a_signature_made_with_another_secret_is_refused() -> None:
    assert reason_of(sign_request(payload_for(), SecretStr("someone-elses-secret"))) == "signature_mismatch"


def test_a_flipped_signature_bit_is_refused() -> None:
    assert reason_of(sign_request(payload_for(), META_SECRET, tamper=True)) == "signature_mismatch"


def test_a_payload_swapped_under_a_valid_signature_is_refused() -> None:
    genuine = sign_request(payload_for("111"), META_SECRET)
    forged_payload = sign_request(payload_for("222"), META_SECRET).split(".")[1]

    assert reason_of(f"{genuine.split('.')[0]}.{forged_payload}") == "signature_mismatch"


def test_characters_outside_the_base64url_alphabet_are_refused() -> None:
    value = sign_request(payload_for(), META_SECRET)

    assert reason_of(value.replace(".", ".!")) == "malformed_segment"


@pytest.mark.parametrize("algorithm", ["HMAC-SHA1", "none", "HS256", ""])
def test_any_algorithm_other_than_hmac_sha256_is_refused_even_when_the_mac_matches(algorithm: str) -> None:
    value = sign_request({**payload_for(), "algorithm": algorithm}, META_SECRET)

    assert reason_of(value) == "unsupported_algorithm"


def test_the_algorithm_name_is_compared_case_insensitively() -> None:
    value = sign_request({**payload_for(issued_at=int(NOW.timestamp())), "algorithm": "hmac-sha256"}, META_SECRET)

    assert verify(value).user_id == ASID


def test_a_payload_without_an_algorithm_or_user_is_malformed() -> None:
    no_algorithm = {"issued_at": int(NOW.timestamp()), "user_id": ASID}
    no_user = {"algorithm": "HMAC-SHA256", "issued_at": int(NOW.timestamp())}

    assert reason_of(sign_request(no_algorithm, META_SECRET)) == "malformed_payload"
    assert reason_of(sign_request(no_user, META_SECRET)) == "malformed_payload"


@pytest.mark.parametrize(
    "value",
    ["", "no-dot", "a.b.c", ".", "x" * (MAX_SIGNED_REQUEST_CHARS + 1), "abc.def", "====.====", "é.é"],
)
def test_structurally_invalid_values_are_refused_before_any_cryptography(value: str) -> None:
    assert reason_of(value) in {"malformed", "malformed_segment", "malformed_payload"}


def test_a_payload_that_is_not_json_is_malformed() -> None:
    garbage = b64url(b"not json at all")

    assert reason_of(f"{garbage}.{garbage}") == "malformed_payload"


def test_an_old_request_is_outside_the_replay_window() -> None:
    old = int((NOW - timedelta(hours=1, seconds=1)).timestamp())
    recent = int((NOW - timedelta(minutes=59)).timestamp())

    assert reason_of(sign_request(payload_for(issued_at=old), META_SECRET)) == "replay_window_exceeded"
    assert verify(sign_request(payload_for(issued_at=recent), META_SECRET)).user_id == ASID


def test_a_request_issued_in_the_future_is_refused_beyond_the_clock_skew() -> None:
    future = int((NOW + timedelta(minutes=6)).timestamp())
    skewed = int((NOW + timedelta(minutes=4)).timestamp())

    assert reason_of(sign_request(payload_for(issued_at=future), META_SECRET)) == "issued_in_the_future"
    assert verify(sign_request(payload_for(issued_at=skewed), META_SECRET)).user_id == ASID


def test_an_expired_request_is_refused_but_a_zero_expiry_is_ignored() -> None:
    now = int(NOW.timestamp())
    expired = sign_request(payload_for(issued_at=now, expires=now - 3600), META_SECRET)
    unlimited = sign_request(payload_for(issued_at=now, expires=0), META_SECRET)

    assert reason_of(expired) == "expired"
    assert verify(unlimited).user_id == ASID


def test_a_request_without_an_issue_time_is_refused_even_when_the_signature_is_valid() -> None:
    payload = {"algorithm": "HMAC-SHA256", "user_id": ASID, "expires": int(NOW.timestamp()) + 600}

    assert reason_of(sign_request(payload, META_SECRET)) == "missing_issued_at"


def test_the_default_replay_window_is_fifteen_minutes() -> None:
    inside = int((NOW - timedelta(minutes=14)).timestamp())
    outside = int((NOW - timedelta(minutes=16)).timestamp())

    accepted = verify_signed_request(sign_request(payload_for(issued_at=inside), META_SECRET), SECRETS, now=NOW)
    with pytest.raises(SignedRequestError) as raised:
        verify_signed_request(sign_request(payload_for(issued_at=outside), META_SECRET), SECRETS, now=NOW)

    assert accepted.user_id == ASID
    assert raised.value.reason == "replay_window_exceeded"


@pytest.mark.parametrize("timestamp", [10**18, -(10**18), 2**63, 99_999_999_999_999])
def test_timestamps_outside_the_representable_range_are_refused_not_raised(timestamp: int) -> None:
    issued = sign_request(payload_for(issued_at=timestamp), META_SECRET)
    expiring = sign_request(payload_for(issued_at=int(NOW.timestamp()), expires=timestamp), META_SECRET)

    assert reason_of(issued) == "timestamp_out_of_range"
    assert reason_of(expiring) == "timestamp_out_of_range"


@pytest.mark.parametrize("user_id", ["", "../etc", "a b", "x" * 65, "1;DROP"])
def test_user_ids_are_restricted_to_a_safe_alphabet(user_id: str) -> None:
    assert reason_of(sign_request(payload_for(user_id), META_SECRET)) == "invalid_user_id"


def test_every_configured_secret_is_tried_and_the_match_is_reported() -> None:
    secrets = [META_SECRET, THREADS_SECRET]

    verified = verify(sign_request(payload_for(issued_at=int(NOW.timestamp())), THREADS_SECRET), secrets)

    assert verified.secret_index == 1
    assert reason_of(sign_request(payload_for(), SecretStr("other")), secrets) == "signature_mismatch"


def test_no_configured_secret_never_verifies_anything() -> None:
    assert reason_of(sign_request(payload_for(), META_SECRET), []) == "signature_mismatch"


def test_the_comparison_is_constant_time(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[int, int]] = []
    original = hmac.compare_digest

    def spy(left: bytes, right: bytes) -> bool:
        calls.append((len(left), len(right)))
        return original(left, right)

    monkeypatch.setattr(signed_request.hmac, "compare_digest", spy)

    verify(sign_request(payload_for(issued_at=int(NOW.timestamp())), META_SECRET))

    assert calls == [(32, 32)]
