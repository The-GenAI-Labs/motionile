import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import httpx
from tests.fakes.platforms.oauth import Consent, Credentials, Grant, parse_authorization
from tests.fakes.platforms.wire import FakePlatform, Handler, Req, reply

from motionile.core.clock import Clock

CLIENT_KEY = "tiktok-client-key-test"
CLIENT_SECRET = "tiktok-client-secret-test-value"  # noqa: S105
AUTHORIZE_PATH = "www.tiktok.com/v2/auth/authorize/"
OP_EXCHANGE = "tiktok.exchange"
OP_CREATOR = "tiktok.creator"
OP_INIT = "tiktok.init"
OP_CHUNK = "tiktok.chunk"
OP_STATUS = "tiktok.status"
OP_LIST = "tiktok.list"


@dataclass(slots=True)
class Publish:
    id: str
    open_id: str
    total: int
    chunk_size: int
    chunk_count: int
    post_info: dict[str, Any]
    source: str
    data: bytearray = field(default_factory=bytearray)
    received_ranges: list[tuple[int, int]] = field(default_factory=list[tuple[int, int]])
    polls_left: int = 1
    failed: str | None = None
    created_at: datetime | None = None
    post_id: str | None = None


def ok(data: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"data": data or {}, "error": {"code": "ok", "message": "", "log_id": "log"}}


def failure(status: int, code: str, message: str) -> httpx.Response:
    return reply(status, {"data": {}, "error": {"code": code, "message": message, "log_id": "log"}})


class TikTokFake(FakePlatform):
    label = "tiktok"

    def __init__(self, clock: Clock, *, redirect_uri: str) -> None:
        super().__init__(clock)
        self.hosts = ("open.tiktokapis.com", "open-upload.tiktokapis.com")
        self.redirect_uri = redirect_uri
        self.credentials = Credentials(clock, "tiktok", lifetime_seconds=86_400)
        self.publishes: dict[str, Publish] = {}
        self.privacy_options = ["PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "SELF_ONLY"]
        self.max_duration_seconds = 600
        self.report_public_ids = False
        self.status_polls = 1
        self.bytes_received = 0
        self.chunk_log: list[tuple[str, int, int]] = []
        self.usernames: dict[str, str] = {"tiktok-open-1": "motionile_tt"}
        self.register()

    def authorize(self, url: str, subject: str = "tiktok-open-1", granted: tuple[str, ...] | None = None) -> Consent:
        seen = parse_authorization(url, client_parameter="client_key", scope_separator=",")
        assert seen.path == AUTHORIZE_PATH
        assert seen.client_id == CLIENT_KEY
        assert seen.redirect_uri == self.redirect_uri
        return self.credentials.consent(seen, subject, granted)

    def issued_secrets(self) -> list[str]:
        return [*self.credentials.secrets(), CLIENT_SECRET]

    def register(self) -> None:
        add = self.router.add
        api = "open.tiktokapis.com"
        add("PUT", "/video/", self.upload, host="open-upload.tiktokapis.com", prefix=True, operation=OP_CHUNK)
        add("POST", "/v2/oauth/token/", self.token, host=api, operation=OP_EXCHANGE)
        add("POST", "/v2/oauth/revoke/", self.revoke, host=api)
        add(
            "POST",
            "/v2/post/publish/creator_info/query/",
            self.authed(self.creator_info),
            host=api,
            operation=OP_CREATOR,
        )
        add("POST", "/v2/post/publish/video/init/", self.authed(self.init), host=api, operation=OP_INIT)
        add("POST", "/v2/post/publish/status/fetch/", self.authed(self.status), host=api, operation=OP_STATUS)
        add("GET", "/v2/user/info/", self.authed(self.user_info), host=api)
        add("POST", "/v2/video/list/", self.authed(self.video_list), host=api, operation=OP_LIST)

    def authed(self, handler: Callable[[Req, Grant], httpx.Response]) -> Handler:
        def wrapped(request: Req) -> httpx.Response:
            grant = self.credentials.lookup(request.bearer)
            if grant is None:
                return failure(401, "access_token_invalid", "The access token is invalid or not found in the request.")
            return handler(request, grant)

        return wrapped

    def revoke(self, request: Req) -> httpx.Response:
        self.credentials.revoke(request.form().get("token", ""))
        return reply(200, {})

    @staticmethod
    def user_info(request: Req, grant: Grant) -> httpx.Response:
        del request
        user = {"open_id": grant.subject, "avatar_url": "https://p16.example/a.jpg", "display_name": "Motionile"}
        return reply(200, ok({"user": user}))

    def token(self, request: Req) -> httpx.Response:
        form = request.form()
        if form.get("client_key") != CLIENT_KEY or form.get("client_secret") != CLIENT_SECRET:
            return reply(401, {"error": "invalid_client", "error_description": "Client key or secret is incorrect"})
        if form.get("grant_type") == "authorization_code":
            record = self.credentials.redeem(form.get("code", ""), CLIENT_KEY, form.get("redirect_uri", ""), None)
            if record is None:
                return reply(
                    400, {"error": "invalid_grant", "error_description": "Authorization code is expired or invalid."}
                )
            grant = self.credentials.mint(record.subject, CLIENT_KEY, record.scopes)
            return reply(200, self.token_body(grant))
        if form.get("grant_type") == "refresh_token":
            renewed = self.credentials.refresh(form.get("refresh_token", ""), CLIENT_KEY)
            if renewed is None:
                return reply(
                    400, {"error": "invalid_grant", "error_description": "Refresh token is invalid or expired."}
                )
            return reply(200, self.token_body(renewed))
        return reply(400, {"error": "unsupported_grant_type"})

    def token_body(self, grant: Grant) -> dict[str, Any]:
        return {
            "access_token": grant.access_token,
            "refresh_token": grant.refresh_token,
            "open_id": grant.subject,
            "scope": ",".join(grant.scopes),
            "expires_in": int((grant.expires_at - self.clock.now()).total_seconds()),
            "refresh_expires_in": 31_536_000,
            "token_type": "Bearer",
        }

    def creator_info(self, request: Req, grant: Grant) -> httpx.Response:
        del request, grant
        return reply(
            200,
            ok(
                {
                    "creator_avatar_url": "https://p16.example/creator.jpg",
                    "creator_username": "motionile_tt",
                    "creator_nickname": "Motionile",
                    "privacy_level_options": self.privacy_options,
                    "comment_disabled": False,
                    "duet_disabled": False,
                    "stitch_disabled": False,
                    "max_video_post_duration_sec": self.max_duration_seconds,
                }
            ),
        )

    def init(self, request: Req, grant: Grant) -> httpx.Response:
        if "video.publish" not in grant.scopes:
            return failure(403, "scope_not_authorized", "The user did not authorize the scope required.")
        body = request.json()
        post_info = body["post_info"]
        if post_info["privacy_level"] not in self.privacy_options:
            return failure(400, "privacy_level_option_mismatch", "Privacy level not available for this creator.")
        if post_info["privacy_level"] != "SELF_ONLY":
            return failure(
                403,
                "unaudited_client_can_only_post_to_private_accounts",
                "Unaudited clients can only post to private accounts.",
            )
        source = body["source_info"]
        identifier = f"v_pub_file~v2-1.{secrets.token_hex(8)}"
        publish = Publish(
            id=identifier,
            open_id=grant.subject,
            total=int(source.get("video_size", 0)),
            chunk_size=int(source.get("chunk_size", 0)),
            chunk_count=int(source.get("total_chunk_count", 1)),
            post_info=post_info,
            source=source["source"],
            polls_left=self.status_polls,
            created_at=self.clock.now(),
        )
        self.publishes[identifier] = publish
        data: dict[str, Any] = {"publish_id": identifier}
        if source["source"] == "FILE_UPLOAD":
            data["upload_url"] = (
                f"https://open-upload.tiktokapis.com/video/?upload_id={secrets.token_hex(6)}&upload_token={identifier}"
            )
        return reply(200, ok(data))

    def upload(self, request: Req) -> httpx.Response:
        publish = self.publishes.get(request.query.get("upload_token", ""))
        if publish is None:
            return failure(404, "invalid_publish_id", "The publish id is unknown")
        span = request.headers["content-range"].removeprefix("bytes ").split("/")[0]
        first, last = (int(item) for item in span.split("-"))
        if first != len(publish.data):
            return failure(416, "invalid_file_upload", "The chunk does not continue the upload")
        self.bytes_received += len(request.body)
        self.chunk_log.append((publish.id, first, last))
        publish.data.extend(request.body)
        publish.received_ranges.append((first, last))
        done = len(publish.data) >= publish.total
        return reply(201 if done else 206, headers={"content-range": f"bytes {first}-{last}/{publish.total}"})

    def status(self, request: Req, grant: Grant) -> httpx.Response:
        del grant
        publish = self.publishes.get(request.json()["publish_id"])
        if publish is None:
            return failure(400, "invalid_publish_id", "Invalid publish id")
        if publish.failed is not None:
            return reply(200, ok({"status": "FAILED", "fail_reason": publish.failed}))
        if publish.source == "FILE_UPLOAD" and len(publish.data) < publish.total:
            return reply(200, ok({"status": "PROCESSING_UPLOAD", "uploaded_bytes": len(publish.data)}))
        if publish.polls_left > 0:
            publish.polls_left -= 1
            return reply(200, ok({"status": "PROCESSING_DOWNLOAD", "uploaded_bytes": len(publish.data)}))
        data: dict[str, Any] = {"status": "PUBLISH_COMPLETE", "uploaded_bytes": len(publish.data)}
        if self.report_public_ids:
            publish.post_id = publish.post_id or str(int(secrets.token_hex(8), 16))
            data["publicaly_available_post_id"] = [int(publish.post_id)]
        return reply(200, ok(data))

    def video_list(self, request: Req, grant: Grant) -> httpx.Response:
        del request
        videos = [
            {
                "id": item.post_id,
                "title": item.post_info.get("title", ""),
                "create_time": int((item.created_at or self.clock.now()).timestamp()),
                "share_url": f"https://www.tiktok.com/@motionile_tt/video/{item.post_id}",
            }
            for item in self.publishes.values()
            if item.open_id == grant.subject and item.post_id is not None
        ]
        return reply(200, ok({"videos": videos}))
