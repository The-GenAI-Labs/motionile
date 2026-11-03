import base64
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import httpx
from tests.fakes.platforms.oauth import Consent, Credentials, Grant, parse_authorization
from tests.fakes.platforms.wire import FakePlatform, Handler, Req, instant, reply

from motionile.core.clock import Clock

CLIENT_ID = "x-client-id-test"
CLIENT_SECRET = "x-client-secret-test-value"  # noqa: S105
AUTHORIZE_PATH = "x.com/i/oauth2/authorize"
OP_EXCHANGE = "x.exchange"
OP_INITIALIZE = "x.initialize"
OP_APPEND = "x.append"
OP_FINALIZE = "x.finalize"
OP_POST = "x.post"
OP_LOOKUP = "x.lookup"
OP_TIMELINE = "x.timeline"


@dataclass(slots=True)
class MediaUpload:
    id: str
    total: int
    segments: dict[int, bytes] = field(default_factory=dict[int, bytes])
    finalized: bool = False
    polls_left: int = 2


@dataclass(slots=True)
class Tweet:
    id: str
    author: str
    text: str
    media_id: str
    created_at: datetime
    made_with_ai: bool | None


def problem(status: int, title: str, detail: str, kind: str) -> httpx.Response:
    return reply(status, {"title": title, "detail": detail, "type": kind, "status": status})


class XFake(FakePlatform):
    label = "x"

    def __init__(self, clock: Clock, *, redirect_uri: str) -> None:
        super().__init__(clock)
        self.hosts = ("api.x.com",)
        self.redirect_uri = redirect_uri
        self.credentials = Credentials(clock, "x", lifetime_seconds=7200)
        self.users: dict[str, tuple[str, str]] = {"x-user-1": ("motionile_x", "Motionile X")}
        self.uploads: dict[str, MediaUpload] = {}
        self.tweets: dict[str, Tweet] = {}
        self.bytes_received = 0
        self.append_log: list[tuple[str, int]] = []
        self.stamp_age = timedelta(minutes=2)
        self.status_polls = 2
        self.register()

    def authorize(self, url: str, subject: str = "x-user-1", granted: tuple[str, ...] | None = None) -> Consent:
        seen = parse_authorization(url)
        assert seen.path == AUTHORIZE_PATH
        assert seen.client_id == CLIENT_ID
        assert seen.redirect_uri == self.redirect_uri
        assert seen.challenge is not None
        assert seen.challenge_method == "S256"
        return self.credentials.consent(seen, subject, granted)

    def issued_secrets(self) -> list[str]:
        return [*self.credentials.secrets(), CLIENT_SECRET]

    def register(self) -> None:
        add = self.router.add
        add("POST", "/2/oauth2/token", self.token, operation=OP_EXCHANGE)
        add("POST", "/2/oauth2/revoke", self.revoke)
        add("GET", "/2/users/me", self.authed(self.me))
        add("POST", "/2/media/upload/initialize", self.authed(self.initialize), operation=OP_INITIALIZE)
        add("GET", "/2/media/upload", self.authed(self.media_status))
        add("POST", "/2/media/upload/{media}/append", self.authed(self.append), operation=OP_APPEND)
        add("POST", "/2/media/upload/{media}/finalize", self.authed(self.finalize), operation=OP_FINALIZE)
        add("POST", "/2/tweets", self.authed(self.create_tweet), operation=OP_POST)
        add("GET", "/2/tweets/{tweet}", self.authed(self.lookup), operation=OP_LOOKUP)
        add("GET", "/2/users/{user}/tweets", self.authed(self.timeline), operation=OP_TIMELINE)

    def authed(self, handler: Callable[[Req, Grant], httpx.Response]) -> Handler:
        def wrapped(request: Req) -> httpx.Response:
            grant = self.credentials.lookup(request.bearer)
            if grant is None:
                return problem(401, "Unauthorized", "Unauthorized", "about:blank")
            return handler(request, grant)

        return wrapped

    def token(self, request: Req) -> httpx.Response:
        expected = base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
        if request.headers.get("authorization") != f"Basic {expected}":
            return reply(401, {"error": "invalid_client", "error_description": "Missing valid authorization header"})
        form = request.form()
        if form.get("grant_type") == "authorization_code":
            record = self.credentials.redeem(
                form.get("code", ""), CLIENT_ID, form.get("redirect_uri", ""), form.get("code_verifier")
            )
            if record is None:
                return reply(
                    400,
                    {
                        "error": "invalid_request",
                        "error_description": "Value passed for the authorization code was invalid.",
                    },
                )
            return reply(200, self.token_body(self.credentials.mint(record.subject, CLIENT_ID, record.scopes)))
        if form.get("grant_type") == "refresh_token":
            renewed = self.credentials.refresh(form.get("refresh_token", ""), CLIENT_ID, rotate=True)
            if renewed is None:
                return reply(
                    400, {"error": "invalid_request", "error_description": "Value passed for the token was invalid."}
                )
            return reply(200, self.token_body(renewed))
        return reply(400, {"error": "unsupported_grant_type"})

    def token_body(self, grant: Grant) -> dict[str, Any]:
        return {
            "token_type": "bearer",
            "access_token": grant.access_token,
            "refresh_token": grant.refresh_token,
            "expires_in": int((grant.expires_at - self.clock.now()).total_seconds()),
            "scope": " ".join(grant.scopes),
        }

    def revoke(self, request: Req) -> httpx.Response:
        self.credentials.revoke(request.form().get("token", ""))
        return reply(200, {"revoked": True})

    def me(self, request: Req, grant: Grant) -> httpx.Response:
        del request
        username, name = self.users[grant.subject]
        return reply(
            200,
            {
                "data": {
                    "id": grant.subject,
                    "name": name,
                    "username": username,
                    "profile_image_url": "https://pbs.example/x.jpg",
                }
            },
        )

    def initialize(self, request: Req, grant: Grant) -> httpx.Response:
        del grant
        body = request.json()
        if body.get("media_category") != "tweet_video" or body.get("media_type") != "video/mp4":
            return problem(
                400, "Invalid Request", "unsupported media", "https://api.twitter.com/2/problems/invalid-request"
            )
        identifier = str(int(secrets.token_hex(7), 16))
        self.uploads[identifier] = MediaUpload(identifier, int(body["total_bytes"]), polls_left=self.status_polls)
        return reply(200, {"data": {"id": identifier, "media_key": f"7_{identifier}", "expires_after_secs": 86400}})

    def append(self, request: Req, grant: Grant) -> httpx.Response:
        del grant
        media_id = request.params["media"]
        upload = self.uploads.get(media_id)
        if upload is None:
            return problem(
                404, "Not Found Error", "media not found", "https://api.twitter.com/2/problems/resource-not-found"
            )
        parts = {part.name: part for part in request.multipart()}
        index = int(parts["segment_index"].data.decode())
        data = parts["media"].data
        self.bytes_received += len(data)
        self.append_log.append((media_id, index))
        upload.segments[index] = data
        return reply(204)

    def finalize(self, request: Req, grant: Grant) -> httpx.Response:
        del grant
        media_id = request.params["media"]
        upload = self.uploads.get(media_id)
        if upload is None:
            return problem(
                404, "Not Found Error", "media not found", "https://api.twitter.com/2/problems/resource-not-found"
            )
        assembled = b"".join(upload.segments[index] for index in sorted(upload.segments))
        if len(assembled) != upload.total or sorted(upload.segments) != list(range(len(upload.segments))):
            return problem(
                400, "Invalid Request", "segments are missing", "https://api.twitter.com/2/problems/invalid-request"
            )
        upload.finalized = True
        return reply(
            200,
            {"data": {"id": media_id, "processing_info": {"state": "pending", "check_after_secs": 1}}},
        )

    def media_status(self, request: Req, grant: Grant) -> httpx.Response:
        del grant
        upload = self.uploads.get(request.query.get("media_id", ""))
        if upload is None or not upload.finalized:
            return problem(
                404, "Not Found Error", "media not found", "https://api.twitter.com/2/problems/resource-not-found"
            )
        if upload.polls_left > 0:
            upload.polls_left -= 1
            return reply(
                200, {"data": {"id": upload.id, "processing_info": {"state": "in_progress", "check_after_secs": 1}}}
            )
        return reply(200, {"data": {"id": upload.id, "processing_info": {"state": "succeeded"}}})

    def create_tweet(self, request: Req, grant: Grant) -> httpx.Response:
        if "tweet.write" not in grant.scopes:
            return problem(403, "Forbidden", "Forbidden", "https://api.twitter.com/2/problems/oauth1-permissions")
        body = request.json()
        media_id = body["media"]["media_ids"][0]
        upload = self.uploads.get(media_id)
        if upload is None or not upload.finalized or upload.polls_left > 0:
            return problem(
                400, "Invalid Request", "media is not ready", "https://api.twitter.com/2/problems/invalid-request"
            )
        text = body.get("text", "")
        if any(tweet.text == text and tweet.author == grant.subject for tweet in self.tweets.values()):
            return problem(
                403, "Forbidden", "You are not allowed to create a Tweet with duplicate content.", "about:blank"
            )
        identifier = str(int(secrets.token_hex(8), 16))
        self.tweets[identifier] = Tweet(
            identifier, grant.subject, text, media_id, self.clock.now() - self.stamp_age, body.get("made_with_ai")
        )
        return reply(201, {"data": {"id": identifier, "text": text}})

    def lookup(self, request: Req, grant: Grant) -> httpx.Response:
        del grant
        identifier = request.params["tweet"]
        tweet = self.tweets.get(identifier)
        if tweet is None:
            return problem(
                404, "Not Found Error", "tweet not found", "https://api.twitter.com/2/problems/resource-not-found"
            )
        return reply(200, {"data": {"id": tweet.id, "text": tweet.text}})

    def timeline(self, request: Req, grant: Grant) -> httpx.Response:
        del grant
        user_id = request.params["user"]
        start = datetime.fromisoformat(request.query["start_time"].replace("Z", "+00:00"))
        end = datetime.fromisoformat(request.query["end_time"].replace("Z", "+00:00"))
        found = [
            {"id": tweet.id, "text": tweet.text, "created_at": instant(tweet.created_at)}
            for tweet in self.tweets.values()
            if tweet.author == user_id and start <= tweet.created_at <= end
        ]
        return reply(200, {"data": found, "meta": {"result_count": len(found)}})
