import hashlib
import secrets
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from urllib.parse import unquote

import httpx
from tests.fakes.platforms.oauth import Consent, Credentials, Grant, parse_authorization
from tests.fakes.platforms.wire import FakePlatform, Handler, Req, reply

from motionile.core.clock import Clock

CLIENT_ID = "linkedin-client-id-test"
CLIENT_SECRET = "linkedin-client-secret-test-value"  # noqa: S105
PAGES_CLIENT_ID = "linkedin-pages-client-id-test"
PAGES_CLIENT_SECRET = "linkedin-pages-client-secret-test"  # noqa: S105
API_VERSION = "202610"
PART_BYTES = 4 * 1024 * 1024
AUTHORIZE_PATH = "www.linkedin.com/oauth/v2/authorization"
OP_EXCHANGE = "linkedin.exchange"
OP_INIT = "linkedin.init"
OP_PART = "linkedin.part"
OP_FINALIZE = "linkedin.finalize"
OP_POST = "linkedin.post"
OP_FINDER = "linkedin.finder"
OP_USERINFO = "linkedin.userinfo"


@dataclass(slots=True)
class Member:
    subject: str
    name: str
    organizations: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])


@dataclass(slots=True)
class VideoUpload:
    urn: str
    owner: str
    size: int
    parts: list[tuple[int, int]]
    etags: dict[int, str] = field(default_factory=dict[int, str])
    data: dict[int, bytes] = field(default_factory=dict[int, bytes])
    status: str = "WAITING_UPLOAD"
    polls_before_available: int = 0
    finalize_calls: int = 0


@dataclass(slots=True)
class LinkedInPost:
    urn: str
    author: str
    commentary: str
    visibility: str
    video_urn: str
    title: str | None
    created_at: datetime


def linkedin_error(status: int, code: str, message: str) -> httpx.Response:
    return reply(status, {"status": status, "code": code, "message": message})


class LinkedInFake(FakePlatform):
    label = "linkedin"

    def __init__(self, clock: Clock, *, redirect_uri: str, pages_redirect_uri: str) -> None:
        super().__init__(clock)
        self.hosts = ("www.linkedin.com", "api.linkedin.com")
        self.redirect_uris = {CLIENT_ID: redirect_uri, PAGES_CLIENT_ID: pages_redirect_uri}
        self.client_secrets = {CLIENT_ID: CLIENT_SECRET, PAGES_CLIENT_ID: PAGES_CLIENT_SECRET}
        self.credentials = Credentials(clock, "linkedin", lifetime_seconds=5_184_000)
        self.members: dict[str, Member] = {}
        self.uploads: dict[str, VideoUpload] = {}
        self.posts: dict[str, LinkedInPost] = {}
        self.issue_refresh_tokens = False
        self.bytes_received = 0
        self.part_requests: list[tuple[str, int]] = []
        self.add_member("member-1001", organizations=[("5501", "Motionile Page")])
        self.register()

    def add_member(self, subject: str, *, organizations: list[tuple[str, str]] | None = None) -> Member:
        member = Member(subject=subject, name=f"Member {subject}", organizations=list(organizations or []))
        self.members[subject] = member
        return member

    def authorize(
        self, url: str, subject: str = "member-1001", granted: tuple[str, ...] | None = None, *, pages: bool = False
    ) -> Consent:
        seen = parse_authorization(url)
        client = PAGES_CLIENT_ID if pages else CLIENT_ID
        assert seen.path == AUTHORIZE_PATH
        assert seen.client_id == client
        assert seen.redirect_uri == self.redirect_uris[client]
        assert seen.challenge is None
        return self.credentials.consent(seen, subject, granted)

    def issued_secrets(self) -> list[str]:
        return [*self.credentials.secrets(), *self.client_secrets.values()]

    def register(self) -> None:
        add = self.router.add
        site, api = "www.linkedin.com", "api.linkedin.com"
        add("POST", "/oauth/v2/accessToken", self.token, host=site, operation=OP_EXCHANGE)
        add("PUT", "/dms-uploads/", self.put_part, host=site, prefix=True, operation=OP_PART)
        add("GET", "/v2/userinfo", self.userinfo, host=api, operation=OP_USERINFO)
        add("GET", "/rest/organizationAcls", self.versioned(self.organization_acls), host=api)
        add("GET", "/rest/organizations/", self.versioned(self.organization), host=api, prefix=True)
        add("POST", "/rest/videos", self.versioned(self.video_action), host=api)
        add("GET", "/rest/videos/", self.versioned(self.read_video), host=api, prefix=True)
        add("POST", "/rest/posts", self.versioned(self.create_post), host=api, operation=OP_POST)
        add("GET", "/rest/posts", self.versioned(self.finder), host=api, operation=OP_FINDER)
        add("GET", "/rest/posts/", self.versioned(self.read_post), host=api, prefix=True)

    @staticmethod
    def versioned(handler: Handler) -> Handler:
        def checked(request: Req) -> httpx.Response:
            if (
                request.headers.get("linkedin-version") != API_VERSION
                or "x-restli-protocol-version" not in request.headers
            ):
                return linkedin_error(426, "NONEXISTENT_VERSION", "Requested version is not active")
            return handler(request)

        return checked

    def video_action(self, request: Req) -> httpx.Response:
        action = request.query.get("action")
        if action == "initializeUpload":
            return self.guarded(OP_INIT, lambda: self.initialize(request))
        if action == "finalizeUpload":
            return self.guarded(OP_FINALIZE, lambda: self.finalize(request))
        return self.unrouted(request)

    def token(self, request: Req) -> httpx.Response:
        form = request.form()
        client = form.get("client_id", "")
        if self.client_secrets.get(client) != form.get("client_secret"):
            return reply(401, {"error": "invalid_client", "error_description": "Client authentication failed"})
        if form.get("grant_type") == "authorization_code":
            record = self.credentials.redeem(form.get("code", ""), client, form.get("redirect_uri", ""), None)
            if record is None:
                return reply(400, {"error": "invalid_request", "error_description": "Unable to retrieve access token"})
            grant = self.credentials.mint(record.subject, client, record.scopes, with_refresh=self.issue_refresh_tokens)
            return reply(200, self.token_body(grant))
        if form.get("grant_type") == "refresh_token":
            renewed = self.credentials.refresh(form.get("refresh_token", ""), client, lifetime_seconds=5_184_000)
            if renewed is None:
                return reply(
                    400, {"error": "invalid_request", "error_description": "The provided refresh token is invalid"}
                )
            return reply(200, self.token_body(renewed))
        return reply(400, {"error": "unsupported_grant_type"})

    def token_body(self, grant: Grant) -> dict[str, Any]:
        body: dict[str, Any] = {
            "access_token": grant.access_token,
            "expires_in": int((grant.expires_at - self.clock.now()).total_seconds()),
            "scope": ",".join(grant.scopes),
        }
        if grant.refresh_token is not None:
            body["refresh_token"] = grant.refresh_token
        return body

    def authenticated(self, request: Req, scope: str) -> Grant | httpx.Response:
        grant = self.credentials.lookup(request.bearer)
        if grant is None:
            return linkedin_error(401, "REVOKED_ACCESS_TOKEN", "The token used in the request has been revoked.")
        if scope not in grant.scopes:
            return linkedin_error(403, "ACCESS_DENIED", "Not enough permissions to access this resource")
        return grant

    def userinfo(self, request: Req) -> httpx.Response:
        granted = self.authenticated(request, "openid")
        if isinstance(granted, httpx.Response):
            return granted
        member = self.members[granted.subject]
        return reply(200, {"sub": member.subject, "name": member.name, "picture": "https://media.licdn.example/p.jpg"})

    def organization_acls(self, request: Req) -> httpx.Response:
        granted = self.authenticated(request, "rw_organization_admin")
        if isinstance(granted, httpx.Response):
            return granted
        member = self.members[granted.subject]
        elements = [
            {"organization": f"urn:li:organization:{identifier}", "role": "ADMINISTRATOR", "state": "APPROVED"}
            for identifier, _ in member.organizations
        ]
        return reply(200, {"elements": elements})

    def organization(self, request: Req) -> httpx.Response:
        identifier = request.path.removeprefix("/rest/organizations/")
        granted = self.authenticated(request, "rw_organization_admin")
        if isinstance(granted, httpx.Response):
            return granted
        found = next((name for key, name in self.members[granted.subject].organizations if key == identifier), None)
        if found is None:
            return linkedin_error(404, "NOT_FOUND", "Organization not found")
        return reply(200, {"localizedName": found, "vanityName": found.lower().replace(" ", "-")})

    def owner_scope(self, grant: Grant, owner: str) -> str | None:
        member = self.members[grant.subject]
        if owner == f"urn:li:person:{member.subject}" and "w_member_social" in grant.scopes:
            return owner
        organizations = {f"urn:li:organization:{key}" for key, _ in member.organizations}
        if owner in organizations and "w_organization_social" in grant.scopes:
            return owner
        return None

    def initialize(self, request: Req) -> httpx.Response:
        granted = self.credentials.lookup(request.bearer)
        if granted is None:
            return linkedin_error(401, "REVOKED_ACCESS_TOKEN", "The token used in the request has been revoked.")
        body = request.json()["initializeUploadRequest"]
        if self.owner_scope(granted, body["owner"]) is None:
            return linkedin_error(403, "ACCESS_DENIED", "Not enough permissions to access this resource")
        size = int(body["fileSizeBytes"])
        urn = f"urn:li:video:{secrets.token_hex(6)}"
        parts: list[tuple[int, int]] = []
        first = 0
        while first < size:
            last = min(first + PART_BYTES, size) - 1
            parts.append((first, last))
            first = last + 1
        self.uploads[urn] = VideoUpload(urn=urn, owner=body["owner"], size=size, parts=parts)
        identifier = urn.rsplit(":", 1)[1]
        instructions = [
            {
                "uploadUrl": f"https://www.linkedin.com/dms-uploads/{identifier}/{index}",
                "firstByte": first_byte,
                "lastByte": last_byte,
            }
            for index, (first_byte, last_byte) in enumerate(parts)
        ]
        expires = int((self.clock.now().timestamp() + 3600) * 1000)
        return reply(
            200,
            {
                "value": {
                    "video": urn,
                    "uploadUrlsExpireAt": expires,
                    "uploadInstructions": instructions,
                    "uploadToken": "",
                }
            },
        )

    def put_part(self, request: Req) -> httpx.Response:
        segments = request.path.removeprefix("/dms-uploads/").split("/")
        urn = f"urn:li:video:{segments[0]}"
        upload = self.uploads.get(urn)
        if upload is None:
            return linkedin_error(404, "NOT_FOUND", "Unknown upload")
        index = int(segments[1])
        first, last = upload.parts[index]
        if len(request.body) != last - first + 1:
            return linkedin_error(400, "INVALID_VALUE_FOR_FIELD", "Part has the wrong size")
        self.bytes_received += len(request.body)
        self.part_requests.append((urn, index))
        etag = hashlib.md5(request.body, usedforsecurity=False).hexdigest()
        upload.etags[index] = etag
        upload.data[index] = request.body
        return reply(200, headers={"etag": f'"{etag}"'})

    def finalize(self, request: Req) -> httpx.Response:
        granted = self.credentials.lookup(request.bearer)
        if granted is None:
            return linkedin_error(401, "REVOKED_ACCESS_TOKEN", "The token used in the request has been revoked.")
        body = request.json()["finalizeUploadRequest"]
        upload = self.uploads.get(body["video"])
        if upload is None:
            return linkedin_error(404, "NOT_FOUND", "Unknown video")
        upload.finalize_calls += 1
        expected = [upload.etags.get(index) for index in range(len(upload.parts))]
        if body["uploadedPartIds"] != expected or None in expected:
            return linkedin_error(400, "INVALID_VALUE_FOR_FIELD", "Uploaded part identifiers do not match")
        upload.status = "PROCESSING"
        return reply(200, {})

    def read_video(self, request: Req) -> httpx.Response:
        urn = unquote(request.path.removeprefix("/rest/videos/"))
        granted = self.credentials.lookup(request.bearer)
        if granted is None:
            return linkedin_error(401, "REVOKED_ACCESS_TOKEN", "The token used in the request has been revoked.")
        upload = self.uploads.get(urn)
        if upload is None:
            return linkedin_error(404, "NOT_FOUND", "Unknown video")
        if upload.status == "PROCESSING":
            if upload.polls_before_available > 0:
                upload.polls_before_available -= 1
            else:
                upload.status = "AVAILABLE"
        return reply(200, {"status": upload.status})

    def create_post(self, request: Req) -> httpx.Response:
        granted = self.credentials.lookup(request.bearer)
        if granted is None:
            return linkedin_error(401, "REVOKED_ACCESS_TOKEN", "The token used in the request has been revoked.")
        body = request.json()
        if self.owner_scope(granted, body["author"]) is None:
            return linkedin_error(403, "ACCESS_DENIED", "Not enough permissions to access this resource")
        media = body["content"]["media"]
        upload = self.uploads.get(media["id"])
        if upload is None or upload.status != "AVAILABLE":
            return linkedin_error(400, "INVALID_VIDEO_ID", "The video is not available")
        urn = f"urn:li:share:{secrets.token_hex(6)}"
        self.posts[urn] = LinkedInPost(
            urn=urn,
            author=body["author"],
            commentary=body["commentary"],
            visibility=body["visibility"],
            video_urn=media["id"],
            title=media.get("title"),
            created_at=self.clock.now(),
        )
        return reply(201, headers={"x-restli-id": urn})

    @staticmethod
    def post_resource(post: LinkedInPost) -> dict[str, Any]:
        return {
            "id": post.urn,
            "commentary": post.commentary,
            "createdAt": int(post.created_at.timestamp() * 1000),
            "lifecycleState": "PUBLISHED",
            "content": {"media": {"id": post.video_urn}},
        }

    def read_post(self, request: Req) -> httpx.Response:
        urn = unquote(request.path.removeprefix("/rest/posts/"))
        granted = self.credentials.lookup(request.bearer)
        if granted is None:
            return linkedin_error(401, "REVOKED_ACCESS_TOKEN", "The token used in the request has been revoked.")
        post = self.posts.get(urn)
        if post is None:
            return linkedin_error(404, "NOT_FOUND", "Post not found")
        return reply(200, self.post_resource(post))

    def finder(self, request: Req) -> httpx.Response:
        granted = self.credentials.lookup(request.bearer)
        if granted is None:
            return linkedin_error(401, "REVOKED_ACCESS_TOKEN", "The token used in the request has been revoked.")
        if request.headers.get("x-restli-method") != "FINDER":
            return linkedin_error(400, "INVALID_VALUE_FOR_FIELD", "The finder header is missing")
        author = request.query.get("author", "")
        posts = [self.post_resource(post) for post in self.posts.values() if post.author == author]
        return reply(200, {"elements": posts})
