import base64
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import pytest

from motionile.core.security.encryption import DecryptionError, KeyRing
from motionile.modules.auth.mfa_vault import MfaSecretVault
from motionile.modules.auth.recovery_codes import (
    RECOVERY_ALPHABET,
    RECOVERY_CODE_COUNT,
    new_recovery_codes,
    normalize_recovery_code,
)
from motionile.modules.auth.totp import (
    PERIOD_SECONDS,
    code_at,
    encode_secret,
    matching_step,
    new_secret,
    provisioning_uri,
    time_step,
)

RFC_6238_SHA1_SECRET = b"12345678901234567890"
RFC_6238_SHA1_VECTORS = (
    (59, "94287082"),
    (1111111109, "07081804"),
    (1111111111, "14050471"),
    (1234567890, "89005924"),
    (2000000000, "69279037"),
    (20000000000, "65353130"),
)
MOMENT = datetime(2026, 11, 14, 9, 30, 15, tzinfo=UTC)


@pytest.mark.parametrize(("unix_time", "expected"), RFC_6238_SHA1_VECTORS)
def test_codes_match_the_rfc_6238_sha1_vectors(unix_time: int, expected: str) -> None:
    step = time_step(datetime.fromtimestamp(unix_time, tz=UTC))

    assert code_at(RFC_6238_SHA1_SECRET, step, digits=8) == expected


def test_six_digit_codes_are_the_low_digits_of_the_rfc_vectors() -> None:
    step = time_step(datetime.fromtimestamp(59, tz=UTC))

    assert code_at(RFC_6238_SHA1_SECRET, step) == "287082"


@pytest.mark.parametrize("offset", [-1, 0, 1])
def test_the_previous_current_and_next_step_are_accepted(offset: int) -> None:
    secret = new_secret()
    step = time_step(MOMENT) + offset

    assert matching_step(secret, code_at(secret, step), MOMENT, last_used_step=None) == step


@pytest.mark.parametrize("offset", [-3, -2, 2, 3])
def test_codes_outside_the_window_are_refused(offset: int) -> None:
    secret = new_secret()
    code = code_at(secret, time_step(MOMENT) + offset)

    assert matching_step(secret, code, MOMENT, last_used_step=None) is None


def test_a_code_at_or_before_the_last_used_step_is_refused() -> None:
    secret = new_secret()
    current = time_step(MOMENT)

    assert matching_step(secret, code_at(secret, current), MOMENT, last_used_step=current) is None
    assert matching_step(secret, code_at(secret, current - 1), MOMENT, last_used_step=current - 1) is None
    assert matching_step(secret, code_at(secret, current + 1), MOMENT, last_used_step=current) == current + 1


def test_a_wrong_code_is_refused() -> None:
    secret = new_secret()
    valid = {code_at(secret, time_step(MOMENT) + offset) for offset in (-1, 0, 1)}
    wrong = next(f"{value:06d}" for value in range(1_000_000) if f"{value:06d}" not in valid)

    assert matching_step(secret, wrong, MOMENT, last_used_step=None) is None


def test_secrets_are_twenty_random_bytes_in_unpadded_base32() -> None:
    secret = new_secret()
    encoded = encode_secret(secret)

    assert len(secret) == 20
    assert secret != new_secret()
    assert len(encoded) == 32
    assert "=" not in encoded
    assert base64.b32decode(encoded) == secret


def test_the_provisioning_uri_names_the_issuer_and_the_masked_account() -> None:
    secret = new_secret()
    uri = provisioning_uri(secret, "r•••@e•••.com")
    parts = urlsplit(uri)
    query = parse_qs(parts.query)

    assert parts.scheme == "otpauth"
    assert parts.netloc == "totp"
    assert parts.path.startswith("/Motionile:r")
    assert query == {
        "secret": [encode_secret(secret)],
        "issuer": ["Motionile"],
        "algorithm": ["SHA1"],
        "digits": ["6"],
        "period": [str(PERIOD_SECONDS)],
    }


def test_time_steps_are_thirty_seconds_long() -> None:
    assert time_step(MOMENT + timedelta(seconds=PERIOD_SECONDS)) == time_step(MOMENT) + 1


def test_recovery_codes_are_ten_distinct_grouped_codes_from_the_unambiguous_alphabet() -> None:
    codes = new_recovery_codes()

    assert len(codes) == RECOVERY_CODE_COUNT
    assert len(set(codes)) == RECOVERY_CODE_COUNT
    for code in codes:
        groups = code.split("-")
        assert [len(group) for group in groups] == [4, 4, 2]
        assert all(character in RECOVERY_ALPHABET for character in "".join(groups))
    assert not set("01ilo") & set(RECOVERY_ALPHABET)


@pytest.mark.parametrize("variant", ["ABCD-EFGH-JK", "abcdefghjk", " abcd efgh jk ", "abcd-efgh-jk"])
def test_recovery_codes_are_normalized_before_checking(variant: str) -> None:
    assert normalize_recovery_code(variant) == "abcd-efgh-jk"


@pytest.mark.parametrize("value", ["abcd-efgh-j", "abcd-efgh-jkl", "abcd-efgh-j0", "abcd-efgh-jl", "123456"])
def test_malformed_recovery_codes_are_rejected(value: str) -> None:
    assert normalize_recovery_code(value) is None


def test_the_vault_binds_the_secret_to_its_user() -> None:
    vault = MfaSecretVault(KeyRing({1: b"k" * 32}))
    secret = new_secret()
    sealed = vault.seal(UUID(int=1), secret)

    assert vault.open(UUID(int=1), sealed) == secret
    assert secret not in sealed.ciphertext
    assert "ciphertext" not in repr(sealed)
    with pytest.raises(DecryptionError):
        vault.open(UUID(int=2), sealed)


def test_the_vault_reports_secrets_sealed_under_an_older_key() -> None:
    old = MfaSecretVault(KeyRing({1: b"k" * 32}))
    rotated = MfaSecretVault(KeyRing({1: b"k" * 32, 2: b"n" * 32}))
    sealed = old.seal(UUID(int=1), new_secret())

    assert rotated.needs_rotation(sealed)
    assert not rotated.needs_rotation(rotated.seal(UUID(int=1), rotated.open(UUID(int=1), sealed)))
