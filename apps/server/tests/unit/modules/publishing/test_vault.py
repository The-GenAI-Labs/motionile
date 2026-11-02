from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import SecretStr
from tests.fakes.publishing import KEY_ONE, KEY_TWO, USER

from motionile.core.security.encryption import KeyRing
from motionile.modules.publishing import CredentialsUnreadableError, CredentialVault
from motionile.modules.publishing.providers import TokenSet

ACCESS = "ya29.a0AfH6SMBx-very-secret-access-token-0123456789"
REFRESH = "1//0gRefreshTokenValueThatMustNeverLeak0123456789"


def make_tokens() -> TokenSet:
    return TokenSet(
        access_token=SecretStr(ACCESS),
        refresh_token=SecretStr(REFRESH),
        expires_at=datetime(2026, 11, 2, 13, 0, tzinfo=UTC),
        scopes=("a", "b"),
        extra={"site": "https://example.com"},
    )


def test_tokens_round_trip_and_are_not_stored_in_clear() -> None:
    vault = CredentialVault(KeyRing({1: KEY_ONE}))
    account_id = uuid4()

    sealed = vault.seal(account_id, make_tokens())
    opened = vault.open(account_id, sealed)

    assert ACCESS.encode() not in sealed.ciphertext
    assert REFRESH.encode() not in sealed.ciphertext
    assert len(sealed.nonce) == 12
    assert sealed.key_version == 1
    assert opened.access_token.get_secret_value() == ACCESS
    assert opened.refresh_token is not None
    assert opened.refresh_token.get_secret_value() == REFRESH
    assert opened.expires_at == datetime(2026, 11, 2, 13, 0, tzinfo=UTC)
    assert opened.scopes == ("a", "b")
    assert opened.extra == {"site": "https://example.com"}


def test_sealing_the_same_tokens_twice_uses_a_fresh_nonce() -> None:
    vault = CredentialVault(KeyRing({1: KEY_ONE}))
    account_id = uuid4()

    first = vault.seal(account_id, make_tokens())
    second = vault.seal(account_id, make_tokens())

    assert first.nonce != second.nonce
    assert first.ciphertext != second.ciphertext


def test_credentials_are_bound_to_their_account() -> None:
    vault = CredentialVault(KeyRing({1: KEY_ONE}))
    sealed = vault.seal(uuid4(), make_tokens())

    with pytest.raises(CredentialsUnreadableError):
        vault.open(uuid4(), sealed)


def test_rotation_re_encrypts_under_the_active_key_and_keeps_the_tokens() -> None:
    account_id = uuid4()
    old = CredentialVault(KeyRing({1: KEY_ONE})).seal(account_id, make_tokens())
    rotated_vault = CredentialVault(KeyRing({1: KEY_ONE, 2: KEY_TWO}))

    assert rotated_vault.active_key_version == 2
    assert rotated_vault.needs_rotation(old)
    rotated = rotated_vault.rotate(account_id, old)

    assert rotated.key_version == 2
    assert not rotated_vault.needs_rotation(rotated)
    assert rotated_vault.open(account_id, rotated).access_token.get_secret_value() == ACCESS


def test_a_value_sealed_under_a_retired_key_is_unreadable_once_the_key_is_gone() -> None:
    account_id = uuid4()
    old = CredentialVault(KeyRing({1: KEY_ONE})).seal(account_id, make_tokens())

    with pytest.raises(CredentialsUnreadableError):
        CredentialVault(KeyRing({2: KEY_TWO})).open(account_id, old)


def test_the_representations_of_tokens_never_contain_the_secrets() -> None:
    tokens = make_tokens()

    rendered = " ".join([repr(tokens), str(tokens), f"{tokens}", repr([tokens]), repr({"tokens": tokens})])

    assert ACCESS not in rendered
    assert REFRESH not in rendered
    assert "redacted" in rendered


def test_a_selection_is_bound_to_its_user_and_identifier() -> None:
    vault = CredentialVault(KeyRing({1: KEY_ONE}))
    sealed = vault.seal_selection("selection-1", USER, b"payload")

    assert vault.open_selection("selection-1", USER, sealed) == b"payload"
    with pytest.raises(CredentialsUnreadableError):
        vault.open_selection("selection-2", USER, sealed)
    with pytest.raises(CredentialsUnreadableError):
        vault.open_selection("selection-1", uuid4(), sealed)
