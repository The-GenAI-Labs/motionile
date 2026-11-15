import hashlib
from importlib.resources import files
from ipaddress import IPv4Address

import httpx
import pytest

from motionile.core.config import OutboundHttpSettings
from motionile.core.errors import ValidationAppError
from motionile.core.http.safe_client import IPAddress, SafeHttpClient
from motionile.core.security.passwords import Passwords, common_passwords, is_common

LIST_SHA256 = "68782d6a4a19a4768d5f15dd66bd534e7a33055cc755411e33f16d18c50fdcce"
LIST_ENTRIES = 10_001


async def public_resolver(host: str, port: int) -> list[IPAddress]:
    del host, port
    return [IPv4Address("93.184.216.34")]


def hibp_down(requests: list[httpx.Request]) -> SafeHttpClient:
    def refuse(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        raise httpx.ConnectError("unreachable", request=request)

    return SafeHttpClient(OutboundHttpSettings(), resolver=public_resolver, transport=httpx.MockTransport(refuse))


def test_the_shipped_list_is_the_recorded_seclists_file() -> None:
    folder = files("motionile.core.security").joinpath("data")
    content = folder.joinpath("common-passwords.txt").read_bytes()
    licence = folder.joinpath("common-passwords.LICENSE").read_text(encoding="utf-8")

    assert hashlib.sha256(content).hexdigest() == LIST_SHA256
    assert len(common_passwords()) == LIST_ENTRIES
    assert licence.startswith("MIT License")
    assert "Daniel Miessler" in licence


@pytest.mark.parametrize("password", ["1234567890", "QWERTYUIOP", "Basketball", "experience"])
def test_common_passwords_are_matched_without_regard_to_case(password: str) -> None:
    assert is_common(password)


@pytest.mark.parametrize("check_breaches", [True, False])
async def test_a_common_password_is_refused_when_the_breach_service_is_down(*, check_breaches: bool) -> None:
    requests: list[httpx.Request] = []
    client = hibp_down(requests)
    try:
        with pytest.raises(ValidationAppError) as error:
            await Passwords(client, check_breaches=check_breaches).validate("qwertyuiop")
    finally:
        await client.aclose()

    assert error.value.code == "password_breached"
    assert requests == []


async def test_an_uncommon_password_still_passes_when_the_breach_service_is_down() -> None:
    requests: list[httpx.Request] = []
    client = hibp_down(requests)
    try:
        await Passwords(client, check_breaches=True).validate("a-long-and-uncommon-passphrase")
    finally:
        await client.aclose()

    assert len(requests) == 1
