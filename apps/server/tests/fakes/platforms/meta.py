import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

import httpx
from tests.fakes.platforms.cdn import SignedMedia
from tests.fakes.platforms.oauth import Consent, Credentials, Grant, parse_authorization
from tests.fakes.platforms.wire import FakePlatform, Handler, Req, instant, reply

from motionile.core.clock import Clock

APP_ID = "facebook-app-id-test"
APP_SECRET = "facebook-app-secret-test-value"  # noqa: S105
THREADS_APP_ID = "threads-app-id-test"
THREADS_APP_SECRET = "threads-app-secret-test-value"  # noqa: S105
VERSION_PREFIX = re.compile(r"^/v\d+\.\d+")
OP_PAGE_START = "meta.page.start"
OP_PAGE_FINISH = "meta.page.finish"
OP_PAGE_RUPLOAD = "meta.page.rupload"
OP_IG_CONTAINER = "meta.instagram.container"
OP_IG_PUBLISH = "meta.instagram.publish"
OP_THREADS_CONTAINER = "meta.threads.container"
OP_THREADS_PUBLISH = "meta.threads.publish"
OP_LISTING = "meta.listing"
OP_STATUS = "meta.status"


def graph_error(code: int, message: str, *, subcode: int | None = None, status: int = 400) -> httpx.Response:
    body: dict[str, Any] = {"message": message, "type": "OAuthException", "code": code, "fbtrace_id": "trace"}
    if subcode is not None:
        body["error_subcode"] = subcode
    return reply(status, {"error": body})


@dataclass(slots=True)
class InstagramAccount:
    id: str
    username: str


@dataclass(slots=True)
class Page:
    id: str
    name: str
    tasks: list[str] = field(default_factory=lambda: ["CREATE_CONTENT", "MANAGE"])
    instagram: InstagramAccount | None = None


@dataclass(slots=True)
class FacebookUser:
    subject: str
    pages: list[Page] = field(default_factory=list[Page])


@dataclass(slots=True)
class Reel:
    video_id: str
    page_id: str
    file_url: str | None = None
    fetched: bytes | None = None
    description: str = ""
    title: str | None = None
    published: bool = False
    polls_left: int = 2
    updated_at: datetime | None = None
    upload_failed: bool = False


@dataclass(slots=True)
class Container:
    id: str
    owner_id: str
    values: dict[str, str]
    fetched: bytes | None
    polls_left: int
    published: bool = False
    error: str | None = None


@dataclass(slots=True)
class Media:
    id: str
    owner_id: str
    caption: str
    permalink: str
    created_at: datetime
    container_id: str


class GraphFake(FakePlatform):
    label = "graph"

    def __init__(self, clock: Clock, cdn: SignedMedia, *, redirect_uris: frozenset[str]) -> None:
        super().__init__(clock)
        self.hosts = ("graph.facebook.com", "rupload.facebook.com")
        self.cdn = cdn
        self.redirect_uris = redirect_uris
        self.credentials = Credentials(clock, "facebook", lifetime_seconds=3600)
        self.users: dict[str, FacebookUser] = {}
        self.page_tokens: dict[str, Grant] = {}
        self.reels: dict[str, Reel] = {}
        self.containers: dict[str, Container] = {}
        self.media: dict[str, Media] = {}
        self.exchanged: list[str] = []
        self.version_seen: list[str] = []
        self.container_polls = 2
        self.quota_usage = 0
        self.add_user(
            "fb-user-1", [Page("1100001", "Motionile Page", instagram=InstagramAccount("1780001", "motionile_ig"))]
        )
        self.register()

    def add_user(self, subject: str, pages: list[Page]) -> FacebookUser:
        user = FacebookUser(subject, pages)
        self.users[subject] = user
        return user

    def authorize(self, url: str, subject: str = "fb-user-1", granted: tuple[str, ...] | None = None) -> Consent:
        seen = parse_authorization(url, scope_separator=",")
        assert seen.path.startswith("www.facebook.com/v")
        assert seen.path.endswith("/dialog/oauth")
        assert seen.client_id == APP_ID
        assert seen.redirect_uri in self.redirect_uris
        return self.credentials.consent(seen, subject, granted)

    def issued_secrets(self) -> list[str]:
        return [*self.credentials.secrets(), *self.page_tokens, APP_SECRET]

    def register(self) -> None:
        add = self.router.add
        add("POST", "/video-upload/", self.rupload, host="rupload.facebook.com", prefix=True, operation=OP_PAGE_RUPLOAD)
        add("GET", "/oauth/access_token", self.token)
        add("POST", "/oauth/access_token", self.token)
        add("GET", "/me", self.authed(self.profile))
        add("GET", "/me/permissions", self.authed(self.permissions))
        add("GET", "/me/accounts", self.authed(self.accounts))
        add("GET", "/{owner}/video_reels", self.authed(self.list_reels), operation=OP_LISTING)
        add("POST", "/{owner}/video_reels", self.authed(self.reel_phase))
        add("GET", "/{owner}/content_publishing_limit", self.authed(self.publishing_limit))
        add("POST", "/{owner}/media", self.authed(self.create_container), operation=OP_IG_CONTAINER)
        add("GET", "/{owner}/media", self.authed(self.list_media), operation=OP_LISTING)
        add("POST", "/{owner}/media_publish", self.authed(self.publish_container), operation=OP_IG_PUBLISH)
        add("GET", "/{node}", self.authed(self.read_object))

    def route(self, request: Req) -> httpx.Response:
        if request.host == "graph.facebook.com":
            match = VERSION_PREFIX.match(request.path)
            if match is None:
                return self.unrouted(request)
            self.version_seen.append(match.group(0).removeprefix("/"))
            request = replace(request, path=request.path.removeprefix(match.group(0)))
        return super().route(request)

    def authed(self, handler: Callable[[Req, Grant], httpx.Response]) -> Handler:
        def wrapped(request: Req) -> httpx.Response:
            credential = self.resolve(request)
            if isinstance(credential, httpx.Response):
                return credential
            return handler(request, credential)

        return wrapped

    def token(self, request: Req) -> httpx.Response:
        query = {**request.query, **(request.form() if request.body else {})}
        if query.get("client_id") != APP_ID or query.get("client_secret") != APP_SECRET:
            return graph_error(101, "Error validating client secret.")
        if query.get("grant_type") == "fb_exchange_token":
            short = self.credentials.lookup(query.get("fb_exchange_token"))
            if short is None:
                return graph_error(190, "Invalid OAuth access token.")
            long_lived = self.credentials.mint(
                short.subject, APP_ID, short.scopes, lifetime_seconds=5_183_944, with_refresh=False
            )
            self.exchanged.append(long_lived.access_token)
            return reply(
                200, {"access_token": long_lived.access_token, "token_type": "bearer", "expires_in": 5_183_944}
            )
        record = self.credentials.redeem(query.get("code", ""), APP_ID, query.get("redirect_uri", ""), None)
        if record is None:
            return graph_error(100, "This authorization code has been used.", subcode=36009)
        grant = self.credentials.mint(record.subject, APP_ID, record.scopes, lifetime_seconds=3600, with_refresh=False)
        return reply(200, {"access_token": grant.access_token, "token_type": "bearer", "expires_in": 3600})

    def resolve(self, request: Req) -> Grant | httpx.Response:
        token = (
            request.bearer
            or request.query.get("access_token")
            or (request.form().get("access_token") if request.body else None)
        )
        grant = self.credentials.lookup(token)
        if grant is None:
            return graph_error(190, "Error validating access token: Session has expired.", subcode=463)
        return grant

    def user_pages(self, grant: Grant) -> list[Page]:
        return self.users[grant.subject].pages

    def page_grant(self, page: Page, grant: Grant) -> Grant:
        for existing in self.page_tokens.values():
            if existing.extra.get("page") == page.id and existing.subject == grant.subject:
                return existing
        issued = self.credentials.mint(
            grant.subject, APP_ID, grant.scopes, lifetime_seconds=10 * 365 * 86400, with_refresh=False
        )
        issued.extra["page"] = page.id
        self.page_tokens[issued.access_token] = issued
        return issued

    @staticmethod
    def profile(request: Req, grant: Grant) -> httpx.Response:
        del request
        return reply(200, {"id": grant.subject})

    @staticmethod
    def permissions(request: Req, grant: Grant) -> httpx.Response:
        del request
        return reply(200, {"data": [{"permission": scope, "status": "granted"} for scope in grant.scopes]})

    def publishing_limit(self, request: Req, grant: Grant) -> httpx.Response:
        del request, grant
        return reply(
            200, {"data": [{"quota_usage": self.quota_usage, "config": {"quota_total": 50, "quota_duration": 86400}}]}
        )

    def accounts(self, request: Req, grant: Grant) -> httpx.Response:
        wants_instagram = "instagram_business_account" in request.query.get("fields", "")
        data: list[dict[str, Any]] = []
        for page in self.user_pages(grant):
            entry: dict[str, Any] = {
                "id": page.id,
                "name": page.name,
                "access_token": self.page_grant(page, grant).access_token,
                "category": "Education",
                "tasks": page.tasks,
                "picture": {"data": {"url": f"https://scontent.example/{page.id}.jpg"}},
            }
            if wants_instagram and page.instagram is not None:
                entry["instagram_business_account"] = {
                    "id": page.instagram.id,
                    "username": page.instagram.username,
                    "name": page.instagram.username,
                    "profile_picture_url": f"https://scontent.example/{page.instagram.id}.jpg",
                }
            data.append(entry)
        return reply(200, {"data": data})

    def owner_page(self, grant: Grant, owner_id: str) -> Page | None:
        pages = {page.id: page for page in self.user_pages(grant)}
        if grant.extra.get("page") is not None:
            allowed = pages.get(grant.extra["page"])
            if allowed is not None and (
                owner_id == allowed.id or (allowed.instagram and owner_id == allowed.instagram.id)
            ):
                return allowed
            return None
        return None

    def read_object(self, request: Req, grant: Grant) -> httpx.Response:
        identifier = request.params["node"]
        fields = request.query.get("fields", "")
        page = next((item for item in self.user_pages(grant) if item.id == identifier), None)
        if page is not None:
            return reply(200, {"id": page.id, "name": page.name})
        for user_page in self.user_pages(grant):
            if user_page.instagram is not None and user_page.instagram.id == identifier:
                return reply(
                    200,
                    {
                        "id": identifier,
                        "username": user_page.instagram.username,
                        "name": user_page.instagram.username,
                        "profile_picture_url": f"https://scontent.example/{identifier}.jpg",
                    },
                )
        reel = self.reels.get(identifier)
        if reel is not None:
            return self.guarded(OP_STATUS, lambda: self.read_reel(reel, fields))
        container = self.containers.get(identifier)
        if container is not None:
            return self.guarded(OP_STATUS, lambda: self.read_container(container))
        media = self.media.get(identifier)
        if media is not None:
            return reply(200, {"id": media.id, "permalink": media.permalink})
        return graph_error(100, "Unsupported get request. Object does not exist.", subcode=33)

    def reel_phase(self, request: Req, grant: Grant) -> httpx.Response:
        page = self.owner_page(grant, request.params["owner"])
        if page is None:
            return graph_error(200, "(#200) The user hasn't authorized the application to perform this action")
        form = request.form()
        if form.get("upload_phase") == "start":
            return self.guarded(OP_PAGE_START, lambda: self.start_reel(page))
        return self.guarded(OP_PAGE_FINISH, lambda: self.finish_reel(page, form))

    def start_reel(self, page: Page) -> httpx.Response:
        identifier = str(int(secrets.token_hex(5), 16))
        self.reels[identifier] = Reel(video_id=identifier, page_id=page.id, polls_left=self.container_polls)
        return reply(
            200, {"video_id": identifier, "upload_url": f"https://rupload.facebook.com/video-upload/{identifier}"}
        )

    def rupload(self, request: Req) -> httpx.Response:
        identifier = request.path.rsplit("/", 1)[-1]
        reel = self.reels.get(identifier)
        auth = request.headers.get("authorization", "")
        token = auth.removeprefix("OAuth ")
        if reel is None or token not in self.page_tokens:
            return graph_error(190, "Invalid OAuth access token.")
        file_url = request.headers.get("file_url", "")
        reel.file_url = file_url
        reel.fetched = self.cdn.fetch(file_url)
        if reel.fetched is None:
            reel.upload_failed = True
        return reply(200, {"success": True})

    def finish_reel(self, page: Page, form: dict[str, str]) -> httpx.Response:
        reel = self.reels.get(form.get("video_id", ""))
        if reel is None or reel.page_id != page.id:
            return graph_error(100, "Invalid video id", subcode=33)
        reel.description = form.get("description", "")
        reel.title = form.get("title")
        reel.published = True
        reel.updated_at = self.clock.now()
        return reply(200, {"success": True})

    def read_reel(self, reel: Reel, fields: str) -> httpx.Response:
        if "permalink_url" in fields:
            return reply(200, {"permalink_url": f"/reel/{reel.video_id}/"})
        if reel.upload_failed:
            return reply(200, {"status": {"video_status": "upload_failed", "uploading_phase": {"status": "error"}}})
        if reel.polls_left > 0:
            reel.polls_left -= 1
            return reply(200, {"status": {"video_status": "uploading", "uploading_phase": {"status": "in_progress"}}})
        publishing = {"publish_status": "published"} if reel.published else {"publish_status": "not_published"}
        return reply(
            200,
            {
                "status": {
                    "video_status": "ready" if reel.published else "upload_complete",
                    "uploading_phase": {"status": "complete"},
                    "publishing_phase": publishing,
                }
            },
        )

    def list_reels(self, request: Req, grant: Grant) -> httpx.Response:
        page = self.owner_page(grant, request.params["owner"])
        if page is None:
            return graph_error(200, "(#200) The user hasn't authorized the application to perform this action")
        data = [
            {"id": reel.video_id, "description": reel.description, "updated_time": instant(reel.updated_at)}
            for reel in self.reels.values()
            if reel.page_id == page.id and reel.published and reel.updated_at is not None
        ]
        return reply(200, {"data": data})

    def create_container(self, request: Req, grant: Grant) -> httpx.Response:
        owner_id = request.params["owner"]
        if self.owner_page(grant, owner_id) is None:
            return graph_error(200, "(#200) The user hasn't authorized the application to perform this action")
        values = request.form()
        fetched = self.cdn.fetch(values.get("video_url", ""))
        identifier = str(int(secrets.token_hex(6), 16))
        container = Container(
            id=identifier, owner_id=owner_id, values=values, fetched=fetched, polls_left=self.container_polls
        )
        if fetched is None:
            container.error = "Error: 2207052 The media could not be fetched from the provided URI."
        self.containers[identifier] = container
        return reply(200, {"id": identifier})

    def read_container(self, container: Container) -> httpx.Response:
        if container.error is not None:
            return reply(200, {"status_code": "ERROR", "status": container.error})
        if container.published:
            return reply(200, {"status_code": "PUBLISHED", "status": "Published"})
        if container.polls_left > 0:
            container.polls_left -= 1
            return reply(200, {"status_code": "IN_PROGRESS", "status": "Processing"})
        return reply(200, {"status_code": "FINISHED", "status": "Finished"})

    def publish_container(self, request: Req, grant: Grant) -> httpx.Response:
        owner_id = request.params["owner"]
        if self.owner_page(grant, owner_id) is None:
            return graph_error(200, "(#200) The user hasn't authorized the application to perform this action")
        container = self.containers.get(request.form().get("creation_id", ""))
        if container is None or container.owner_id != owner_id:
            return graph_error(100, "Invalid creation id", subcode=2207008)
        if container.error is not None or container.polls_left > 0:
            return graph_error(9007, "Media ID is not available", subcode=2207027)
        container.published = True
        identifier = str(int(secrets.token_hex(6), 16))
        self.media[identifier] = Media(
            id=identifier,
            owner_id=owner_id,
            caption=container.values.get("caption", ""),
            permalink=f"https://www.instagram.com/reel/{identifier}/",
            created_at=self.clock.now(),
            container_id=container.id,
        )
        self.quota_usage += 1
        return reply(200, {"id": identifier})

    def list_media(self, request: Req, grant: Grant) -> httpx.Response:
        del grant
        owner_id = request.params["owner"]
        data = [
            {
                "id": item.id,
                "caption": item.caption,
                "permalink": item.permalink,
                "timestamp": instant(item.created_at),
                "media_type": "VIDEO",
                "media_product_type": "REELS",
            }
            for item in self.media.values()
            if item.owner_id == owner_id
        ]
        return reply(200, {"data": data})


@dataclass(slots=True)
class ThreadsPost:
    id: str
    text: str
    permalink: str
    created_at: datetime


class ThreadsFake(FakePlatform):
    label = "threads"

    def __init__(self, clock: Clock, cdn: SignedMedia, *, redirect_uri: str) -> None:
        super().__init__(clock)
        self.hosts = ("graph.threads.com",)
        self.cdn = cdn
        self.redirect_uri = redirect_uri
        self.credentials = Credentials(clock, "threads", lifetime_seconds=3600)
        self.containers: dict[str, Container] = {}
        self.posts: dict[str, ThreadsPost] = {}
        self.exchanged: list[str] = []
        self.container_polls = 2
        self.usernames: dict[str, str] = {"threads-user-1": "motionile_threads"}
        self.register()

    def authorize(self, url: str, subject: str = "threads-user-1", granted: tuple[str, ...] | None = None) -> Consent:
        seen = parse_authorization(url, scope_separator=",")
        assert seen.path == "threads.com/oauth/authorize"
        assert seen.client_id == THREADS_APP_ID
        assert seen.redirect_uri == self.redirect_uri
        return self.credentials.consent(seen, subject, granted)

    def issued_secrets(self) -> list[str]:
        return [*self.credentials.secrets(), THREADS_APP_SECRET]

    def register(self) -> None:
        add = self.router.add
        add("POST", "/oauth/access_token", self.short_token)
        add("GET", "/access_token", self.long_token)
        add("GET", "/refresh_access_token", self.refreshed)
        add("GET", "/v1.0/me", self.authed(self.profile))
        add("GET", "/v1.0/{owner}/threads_publishing_limit", self.authed(self.publishing_limit))
        add("POST", "/v1.0/{owner}/threads", self.authed(self.create_container), operation=OP_THREADS_CONTAINER)
        add("GET", "/v1.0/{owner}/threads", self.authed(self.listing), operation=OP_LISTING)
        add("POST", "/v1.0/{owner}/threads_publish", self.authed(self.publish), operation=OP_THREADS_PUBLISH)
        add("GET", "/v1.0/{node}", self.authed(self.read))

    def authed(self, handler: Callable[[Req, Grant], httpx.Response]) -> Handler:
        def wrapped(request: Req) -> httpx.Response:
            token = request.bearer or request.query.get("access_token") or request.form().get("access_token")
            grant = self.credentials.lookup(token)
            if grant is None:
                return graph_error(190, "Invalid OAuth access token.", subcode=463)
            return handler(request, grant)

        return wrapped

    def short_token(self, request: Req) -> httpx.Response:
        form = request.form()
        if form.get("client_id") != THREADS_APP_ID or form.get("client_secret") != THREADS_APP_SECRET:
            return reply(400, {"error": {"message": "Invalid client", "type": "OAuthException", "code": 101}})
        record = self.credentials.redeem(form.get("code", ""), THREADS_APP_ID, form.get("redirect_uri", ""), None)
        if record is None:
            return reply(400, {"error": {"message": "Invalid code", "type": "OAuthException", "code": 100}})
        grant = self.credentials.mint(
            record.subject, THREADS_APP_ID, record.scopes, lifetime_seconds=3600, with_refresh=False
        )
        return reply(200, {"access_token": grant.access_token, "user_id": record.subject})

    def long_token(self, request: Req) -> httpx.Response:
        query = request.query
        if query.get("client_secret") != THREADS_APP_SECRET or query.get("grant_type") != "th_exchange_token":
            return reply(400, {"error": {"message": "Invalid request", "type": "OAuthException", "code": 100}})
        short = self.credentials.lookup(query.get("access_token"))
        if short is None:
            return reply(400, {"error": {"message": "Invalid token", "type": "OAuthException", "code": 190}})
        long_lived = self.credentials.mint(
            short.subject, THREADS_APP_ID, short.scopes, lifetime_seconds=5_184_000, with_refresh=False
        )
        self.exchanged.append(long_lived.access_token)
        return reply(200, {"access_token": long_lived.access_token, "token_type": "bearer", "expires_in": 5_184_000})

    def refreshed(self, request: Req) -> httpx.Response:
        current = self.credentials.lookup(request.query.get("access_token"))
        if current is None:
            return reply(400, {"error": {"message": "Invalid token", "type": "OAuthException", "code": 190}})
        renewed = self.credentials.mint(
            current.subject, THREADS_APP_ID, current.scopes, lifetime_seconds=5_184_000, with_refresh=False
        )
        return reply(200, {"access_token": renewed.access_token, "token_type": "bearer", "expires_in": 5_184_000})

    def profile(self, request: Req, grant: Grant) -> httpx.Response:
        del request
        return reply(
            200,
            {
                "id": grant.subject,
                "username": self.usernames.get(grant.subject, "threads_user"),
                "name": "Motionile Threads",
                "threads_profile_picture_url": "https://scontent.example/threads.jpg",
            },
        )

    def publishing_limit(self, request: Req, grant: Grant) -> httpx.Response:
        del request, grant
        return reply(
            200,
            {"data": [{"quota_usage": len(self.posts), "config": {"quota_total": 250, "quota_duration": 86400}}]},
        )

    def create_container(self, request: Req, grant: Grant) -> httpx.Response:
        del grant
        owner_id = request.params["owner"]
        values = request.form()
        fetched = self.cdn.fetch(values.get("video_url", ""))
        identifier = str(int(secrets.token_hex(6), 16))
        container = Container(identifier, owner_id, values, fetched, self.container_polls)
        if fetched is None:
            container.error = "FAILED_DOWNLOADING_VIDEO"
        self.containers[identifier] = container
        return reply(200, {"id": identifier})

    def read(self, request: Req, grant: Grant) -> httpx.Response:
        del grant
        identifier = request.params["node"]
        container = self.containers.get(identifier)
        if container is not None:
            if container.error is not None:
                return reply(200, {"status": "ERROR", "error_message": container.error})
            if container.published:
                return reply(200, {"status": "PUBLISHED"})
            if container.polls_left > 0:
                container.polls_left -= 1
                return reply(200, {"status": "IN_PROGRESS"})
            return reply(200, {"status": "FINISHED"})
        post = self.posts.get(identifier)
        if post is not None and "permalink" in request.query.get("fields", ""):
            return reply(200, {"id": post.id, "permalink": post.permalink})
        return graph_error(100, "Unsupported get request.", subcode=33)

    def publish(self, request: Req, grant: Grant) -> httpx.Response:
        del grant
        owner_id = request.params["owner"]
        container = self.containers.get(request.form().get("creation_id", ""))
        if container is None or container.owner_id != owner_id:
            return graph_error(24, "The requested resource does not exist")
        if container.error is not None or container.polls_left > 0:
            return graph_error(9007, "The media is not ready for publishing, please wait for a moment")
        container.published = True
        identifier = str(int(secrets.token_hex(6), 16))
        self.posts[identifier] = ThreadsPost(
            identifier,
            container.values.get("text", ""),
            f"https://www.threads.com/@motionile/post/{identifier}",
            self.clock.now(),
        )
        return reply(200, {"id": identifier})

    def listing(self, request: Req, grant: Grant) -> httpx.Response:
        del request, grant
        data = [
            {
                "id": post.id,
                "text": post.text,
                "timestamp": instant(post.created_at),
                "permalink": post.permalink,
                "media_type": "VIDEO",
            }
            for post in self.posts.values()
        ]
        return reply(200, {"data": data})
