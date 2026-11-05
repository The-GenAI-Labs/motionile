import asyncio
import secrets
import sys
import time
from http.cookies import SimpleCookie

import httpx

from motionile.scripts.grant_role import grant

API = "http://localhost:8000"
ORIGIN = "http://localhost:3000"
LEGAL_VERSION = "2026-11-04"
INBOX_ATTEMPTS = 40
INBOX_PAUSE_SECONDS = 0.5
ADMIN_ROLE = "super_admin"


class Session:
    def __init__(self, client: httpx.Client) -> None:
        self.client = client
        self.cookies: dict[str, str] = {}

    def send(self, method: str, path: str, body: object | None = None) -> httpx.Response:
        response = self.client.request(
            method,
            API + path,
            json=body,
            headers={
                "Origin": ORIGIN,
                "X-Turnstile-Token": "load-fake-pass",
                "X-CSRF-Token": self.cookies.get("mo_csrf", ""),
                "Cookie": "; ".join(f"{name}={value}" for name, value in self.cookies.items()),
            },
        )
        for header in response.headers.get_list("set-cookie"):
            for name, morsel in SimpleCookie(header).items():
                if morsel.value:
                    self.cookies[name] = morsel.value
                else:
                    self.cookies.pop(name, None)
        return response


def expect(response: httpx.Response, status: int, step: str) -> httpx.Response:
    if response.status_code != status:
        sys.exit(f"{step} failed with {response.status_code}: {response.text}")
    return response


def verification_code(session: Session, email: str) -> str:
    for _ in range(INBOX_ATTEMPTS):
        inbox = session.send("GET", f"/v1/_test/inbox/{email}")
        if inbox.status_code == httpx.codes.OK:
            for message in inbox.json()["messages"]:
                if message.get("template") == "verify_contact" and message.get("code"):
                    return str(message["code"])
        time.sleep(INBOX_PAUSE_SECONDS)
    sys.exit(f"No verification code reached {email}")


def signed_in_admin(client: httpx.Client) -> Session:
    session = Session(client)
    email = f"load-voice-admin-{secrets.token_hex(6)}@example.com"
    password = f"Load-{secrets.token_urlsafe(18)}Aa1!"
    expect(
        session.send(
            "POST",
            "/v1/auth/register",
            {
                "name": "Load voice admin",
                "email": email,
                "password": password,
                "acceptedTermsVersion": LEGAL_VERSION,
                "acceptedPrivacyVersion": LEGAL_VERSION,
            },
        ),
        202,
        "Registration",
    )
    expect(session.send("POST", "/v1/auth/verify", {"code": verification_code(session, email)}), 200, "Verification")
    asyncio.run(grant(email, ADMIN_ROLE))
    return session


def ready_builtin_voice(session: Session) -> str:
    expect(session.send("POST", "/v1/admin/voices/sync"), 200, "Voice sync")
    voices = expect(session.send("GET", "/v1/admin/voices?limit=100"), 200, "Voice listing").json()["items"]
    english = [voice for voice in voices if voice["kind"] == "builtin" and voice["language"] == "en"]
    if not english:
        sys.exit("The provider returned no built-in English voices")
    ready = next((voice for voice in english if voice["status"] == "ready"), None)
    if ready is not None:
        return str(ready["id"])
    candidate = english[0]
    expect(session.send("PATCH", f"/v1/admin/voices/{candidate['id']}", {"status": "ready"}), 200, "Voice update")
    return str(candidate["id"])


def main() -> None:
    with httpx.Client(timeout=30) as client:
        print(f"Built-in voice ready: {ready_builtin_voice(signed_in_admin(client))}")


if __name__ == "__main__":
    main()
