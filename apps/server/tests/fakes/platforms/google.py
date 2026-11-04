import hashlib
import secrets
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from urllib.parse import quote

import httpx
import orjson
from tests.fakes.platforms.oauth import Consent, Credentials, Grant, parse_authorization
from tests.fakes.platforms.wire import FakePlatform, Req, instant, reply

from motionile.core.clock import Clock

CLIENT_ID = "google-client-id-test"
CLIENT_SECRET = "google-client-secret-test-value"  # noqa: S105
YOUTUBE_UPLOAD_SCOPE = "https://www.googleapis.com/auth/youtube.upload"
YOUTUBE_READ_SCOPE = "https://www.googleapis.com/auth/youtube.readonly"
BLOGGER_SCOPE = "https://www.googleapis.com/auth/blogger"
AUTHORIZE_PATH = "accounts.google.com/o/oauth2/v2/auth"
YOUTUBE_SCOPES = (YOUTUBE_UPLOAD_SCOPE, YOUTUBE_READ_SCOPE)
OP_INIT = "google.youtube.init"
OP_CHUNK = "google.youtube.chunk"
OP_STATUS_QUERY = "google.youtube.query"
OP_THUMBNAIL = "google.youtube.thumbnail"
OP_CAPTIONS = "google.youtube.captions"
OP_BLOG_POST = "google.blogger.post"
OP_BLOG_LIST = "google.blogger.list"
OP_EXCHANGE = "google.exchange"
OP_CHANNELS = "google.youtube.channels"


@dataclass(slots=True)
class Channel:
    id: str
    title: str
    custom_url: str
    uploads: str


@dataclass(slots=True)
class Blog:
    id: str
    name: str
    url: str


@dataclass(slots=True)
class GoogleUser:
    subject: str
    channels: list[Channel] = field(default_factory=list[Channel])
    blogs: list[Blog] = field(default_factory=list[Blog])


@dataclass(slots=True)
class UploadSession:
    id: str
    channel_id: str
    total: int
    content_type: str
    metadata: dict[str, Any]
    data: bytearray = field(default_factory=bytearray)
    video_id: str | None = None
    chunks: list[tuple[int, int]] = field(default_factory=list[tuple[int, int]])


@dataclass(slots=True)
class Video:
    id: str
    channel_id: str
    title: str
    description: str
    category_id: str
    privacy_status: str
    made_for_kids: bool
    tags: list[str]
    published_at: datetime
    sha256: str
    size: int
    thumbnail: bytes | None = None
    captions: list[bytes] = field(default_factory=list[bytes])


@dataclass(slots=True)
class Post:
    id: str
    blog_id: str
    title: str
    content: str
    labels: list[str]
    draft: bool
    published_at: datetime
    url: str


def google_error(status: int, reason: str, message: str, grpc_status: str = "") -> httpx.Response:
    return reply(
        status,
        {
            "error": {
                "code": status,
                "message": message,
                "status": grpc_status,
                "errors": [{"reason": reason, "message": message, "domain": "global"}],
            }
        },
    )


def video_id() -> str:
    return secrets.token_urlsafe(9)[:11]


class GoogleFake(FakePlatform):
    label = "google"

    def __init__(self, clock: Clock, *, redirect_uris: frozenset[str]) -> None:
        super().__init__(clock)
        self.hosts = (
            "accounts.google.com",
            "oauth2.googleapis.com",
            "www.googleapis.com",
            "blogger.googleapis.com",
        )
        self.redirect_uris = redirect_uris
        self.credentials = Credentials(clock, "google", lifetime_seconds=3600)
        self.users: dict[str, GoogleUser] = {}
        self.sessions: dict[str, UploadSession] = {}
        self.videos: dict[str, Video] = {}
        self.posts: dict[str, Post] = {}
        self.thumbnails_allowed = True
        self.token_lifetime_seconds = 3600
        self.bytes_received = 0
        self.authorizations: list[str] = []
        self.add_user("google-user")
        self.register()

    def add_user(self, subject: str, *, channels: int = 1, blogs: int = 1) -> GoogleUser:
        user = GoogleUser(subject)
        for index in range(channels):
            suffix = f"{len(self.users):02d}{index:02d}"
            user.channels.append(
                Channel(
                    id=f"UCmotionile{suffix}000000",
                    title=f"Motionile Channel {suffix}",
                    custom_url=f"@motionile{suffix}",
                    uploads=f"UUmotionile{suffix}000000",
                )
            )
        for index in range(blogs):
            suffix = f"{len(self.users):02d}{index:02d}"
            user.blogs.append(
                Blog(f"77700{suffix}", f"Motionile Blog {suffix}", f"https://motionile{suffix}.blogspot.com/")
            )
        self.users[subject] = user
        return user

    def authorize(self, url: str, subject: str = "google-user", granted: tuple[str, ...] | None = None) -> Consent:
        seen = parse_authorization(url)
        assert seen.path == AUTHORIZE_PATH
        assert seen.client_id == CLIENT_ID
        assert seen.redirect_uri in self.redirect_uris
        assert seen.challenge is not None
        assert seen.challenge_method == "S256"
        assert seen.parameters["access_type"] == "offline"
        self.authorizations.append(url)
        return self.credentials.consent(seen, subject, granted)

    def issued_secrets(self) -> list[str]:
        return [*self.credentials.secrets(), CLIENT_SECRET]

    def register(self) -> None:
        add = self.router.add
        add("POST", "/token", self.token, host="oauth2.googleapis.com", operation=OP_EXCHANGE)
        add("POST", "/revoke", self.revoke, host="oauth2.googleapis.com")
        api = "www.googleapis.com"
        add("POST", "/upload/youtube/v3/videos", self.init_upload, host=api, operation=OP_INIT)
        add("PUT", "/upload/youtube/v3/videos", self.upload, host=api)
        add("GET", "/youtube/v3/channels", self.channels, host=api, operation=OP_CHANNELS)
        add("GET", "/youtube/v3/videos", self.videos_list, host=api)
        add("GET", "/youtube/v3/playlistItems", self.playlist_items, host=api)
        add("POST", "/upload/youtube/v3/thumbnails/set", self.set_thumbnail, host=api, operation=OP_THUMBNAIL)
        add("POST", "/upload/youtube/v3/captions", self.insert_caption, host=api, operation=OP_CAPTIONS)
        add("GET", "/blogger/v3/users/self/blogs", self.list_blogs, host=api)
        add("POST", "/blogger/v3/blogs/", self.blog_posts, host=api, prefix=True)
        add("GET", "/blogger/v3/blogs/", self.blog_posts, host=api, prefix=True)

    def token(self, request: Req) -> httpx.Response:
        form = request.form()
        if form.get("client_id") != CLIENT_ID or form.get("client_secret") != CLIENT_SECRET:
            return reply(401, {"error": "invalid_client", "error_description": "Unauthorized"})
        if form.get("grant_type") == "authorization_code":
            record = self.credentials.redeem(
                form.get("code", ""), CLIENT_ID, form.get("redirect_uri", ""), form.get("code_verifier")
            )
            if record is None:
                return reply(400, {"error": "invalid_grant", "error_description": "Bad Request"})
            grant = self.credentials.mint(
                record.subject, CLIENT_ID, record.scopes, lifetime_seconds=self.token_lifetime_seconds
            )
            return reply(200, self.token_body(grant, include_refresh=True))
        if form.get("grant_type") == "refresh_token":
            renewed = self.credentials.refresh(form.get("refresh_token", ""), CLIENT_ID)
            if renewed is None:
                return reply(400, {"error": "invalid_grant", "error_description": "Token has been expired or revoked."})
            return reply(200, self.token_body(renewed, include_refresh=False))
        return reply(400, {"error": "unsupported_grant_type"})

    def token_body(self, grant: Grant, *, include_refresh: bool) -> dict[str, Any]:
        remaining = int((grant.expires_at - self.clock.now()).total_seconds())
        body: dict[str, Any] = {
            "access_token": grant.access_token,
            "expires_in": remaining,
            "scope": " ".join(grant.scopes),
            "token_type": "Bearer",
        }
        if include_refresh:
            body["refresh_token"] = grant.refresh_token
        return body

    def revoke(self, request: Req) -> httpx.Response:
        if self.credentials.revoke(request.form().get("token", "")):
            return reply(200, {})
        return reply(400, {"error": "invalid_token", "error_description": "Token expired or revoked"})

    def authenticated(self, request: Req, scope: str) -> Grant | httpx.Response:
        grant = self.credentials.lookup(request.bearer)
        if grant is None:
            return google_error(401, "authError", "Invalid Credentials", "UNAUTHENTICATED")
        if scope not in grant.scopes:
            return google_error(403, "insufficientPermissions", "Insufficient Permission", "PERMISSION_DENIED")
        return grant

    def user_of(self, grant: Grant) -> GoogleUser:
        return self.users[grant.subject]

    def channels(self, request: Req) -> httpx.Response:
        granted = self.authenticated(request, YOUTUBE_READ_SCOPE)
        if isinstance(granted, httpx.Response):
            return granted
        items = [
            {
                "id": channel.id,
                "snippet": {
                    "title": channel.title,
                    "customUrl": channel.custom_url,
                    "thumbnails": {"default": {"url": f"https://yt3.example/{channel.id}.jpg"}},
                },
                "contentDetails": {"relatedPlaylists": {"uploads": channel.uploads}},
                "status": {"longUploadsStatus": "allowed"},
            }
            for channel in self.user_of(granted).channels
        ]
        return reply(200, {"items": items})

    def init_upload(self, request: Req) -> httpx.Response:
        granted = self.authenticated(request, YOUTUBE_UPLOAD_SCOPE)
        if isinstance(granted, httpx.Response):
            return granted
        metadata = request.json()
        session = UploadSession(
            id=secrets.token_hex(12),
            channel_id=self.user_of(granted).channels[0].id,
            total=int(request.headers["x-upload-content-length"]),
            content_type=request.headers["x-upload-content-type"],
            metadata=metadata,
        )
        self.sessions[session.id] = session
        location = f"https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id={session.id}"
        return reply(200, headers={"location": location})

    def upload(self, request: Req) -> httpx.Response:
        granted = self.authenticated(request, YOUTUBE_UPLOAD_SCOPE)
        if isinstance(granted, httpx.Response):
            return granted
        session = self.sessions.get(request.query.get("upload_id", ""))
        if session is None:
            return reply(404, {"error": {"code": 404, "message": "Not Found"}})
        content_range = request.headers.get("content-range", "")
        if content_range.startswith("bytes */"):
            return self.guarded(OP_STATUS_QUERY, lambda: self.progress(session))
        return self.guarded(OP_CHUNK, lambda: self.append(session, request, content_range))

    def progress(self, session: UploadSession) -> httpx.Response:
        if session.video_id is not None:
            return reply(200, self.video_resource(self.videos[session.video_id]))
        if not session.data:
            return reply(308)
        return reply(308, headers={"range": f"bytes=0-{len(session.data) - 1}"})

    def append(self, session: UploadSession, request: Req, content_range: str) -> httpx.Response:
        span, _, _ = content_range.removeprefix("bytes ").partition("/")
        first = int(span.split("-")[0])
        body = request.body
        self.bytes_received += len(body)
        if first > len(session.data):
            return self.progress(session)
        session.data.extend(body[len(session.data) - first :])
        session.chunks.append((first, first + len(body)))
        if len(session.data) < session.total:
            return self.progress(session)
        return reply(200, self.video_resource(self.finish(session)))

    def finish(self, session: UploadSession) -> Video:
        if session.video_id is not None:
            return self.videos[session.video_id]
        snippet = session.metadata["snippet"]
        status = session.metadata["status"]
        identifier = video_id()
        video = Video(
            id=identifier,
            channel_id=session.channel_id,
            title=snippet["title"],
            description=snippet.get("description", ""),
            category_id=snippet["categoryId"],
            privacy_status=status["privacyStatus"],
            made_for_kids=bool(status["selfDeclaredMadeForKids"]),
            tags=list(snippet.get("tags", [])),
            published_at=self.clock.now(),
            sha256=hashlib.sha256(bytes(session.data)).hexdigest(),
            size=len(session.data),
        )
        self.videos[identifier] = video
        session.video_id = identifier
        return video

    def video_resource(self, video: Video) -> dict[str, Any]:
        return {
            "id": video.id,
            "snippet": {
                "title": video.title,
                "description": video.description,
                "publishedAt": instant(video.published_at),
                "categoryId": video.category_id,
            },
            "status": {
                "uploadStatus": "uploaded",
                "privacyStatus": video.privacy_status,
                "selfDeclaredMadeForKids": video.made_for_kids,
            },
            "processingDetails": {"processingStatus": "processing"},
        }

    def videos_list(self, request: Req) -> httpx.Response:
        granted = self.authenticated(request, YOUTUBE_READ_SCOPE)
        if isinstance(granted, httpx.Response):
            return granted
        wanted = [item for item in request.query.get("id", "").split(",") if item]
        return reply(200, {"items": [self.video_resource(self.videos[item]) for item in wanted if item in self.videos]})

    def playlist_items(self, request: Req) -> httpx.Response:
        granted = self.authenticated(request, YOUTUBE_READ_SCOPE)
        if isinstance(granted, httpx.Response):
            return granted
        playlist = request.query.get("playlistId", "")
        channel = next((item for item in self.user_of(granted).channels if item.uploads == playlist), None)
        if channel is None:
            return google_error(404, "playlistNotFound", "The playlist cannot be found.", "NOT_FOUND")
        recent = sorted(
            (video for video in self.videos.values() if video.channel_id == channel.id),
            key=lambda video: video.published_at,
            reverse=True,
        )
        return reply(200, {"items": [{"snippet": {"resourceId": {"videoId": video.id}}} for video in recent]})

    def set_thumbnail(self, request: Req) -> httpx.Response:
        granted = self.authenticated(request, YOUTUBE_UPLOAD_SCOPE)
        if isinstance(granted, httpx.Response):
            return granted
        if not self.thumbnails_allowed:
            return google_error(
                403,
                "forbidden",
                "The authenticated user doesn't have permissions to upload and set custom video thumbnails.",
                "PERMISSION_DENIED",
            )
        video = self.videos.get(request.query.get("videoId", ""))
        if video is None:
            return google_error(404, "videoNotFound", "The video cannot be found.", "NOT_FOUND")
        video.thumbnail = request.body
        return reply(200, {"items": [{"default": {"url": "https://i.ytimg.example/t.jpg"}}]})

    def insert_caption(self, request: Req) -> httpx.Response:
        granted = self.authenticated(request, YOUTUBE_UPLOAD_SCOPE)
        if isinstance(granted, httpx.Response):
            return granted
        parts = request.multipart()
        metadata = parts[0].data
        video_ref = orjson.loads(metadata)["snippet"]["videoId"]
        video = self.videos.get(video_ref)
        if video is None:
            return google_error(404, "videoNotFound", "The video cannot be found.", "NOT_FOUND")
        video.captions.append(parts[1].data)
        return reply(200, {"id": secrets.token_hex(6)})

    def list_blogs(self, request: Req) -> httpx.Response:
        granted = self.authenticated(request, BLOGGER_SCOPE)
        if isinstance(granted, httpx.Response):
            return granted
        blogs = [{"id": item.id, "name": item.name, "url": item.url} for item in self.user_of(granted).blogs]
        return reply(200, {"items": blogs})

    def blog_posts(self, request: Req) -> httpx.Response:
        segments = request.path.removeprefix("/blogger/v3/blogs/").split("/")
        if len(segments) < 2 or segments[1] != "posts":
            return self.unrouted(request)
        blog_id = segments[0]
        if len(segments) == 2 and request.method == "POST":
            return self.guarded(OP_BLOG_POST, lambda: self.create_post(request, blog_id))
        if len(segments) == 2:
            return self.guarded(OP_BLOG_LIST, lambda: self.list_posts(request, blog_id))
        return self.read_post(request, blog_id, segments[2])

    def create_post(self, request: Req, blog_id: str) -> httpx.Response:
        granted = self.authenticated(request, BLOGGER_SCOPE)
        if isinstance(granted, httpx.Response):
            return granted
        if blog_id not in {blog.id for blog in self.user_of(granted).blogs}:
            return google_error(404, "notFound", "Not Found", "NOT_FOUND")
        body = request.json()
        draft = request.query.get("isDraft") == "true"
        identifier = secrets.token_hex(8)
        post = Post(
            id=identifier,
            blog_id=blog_id,
            title=body["title"],
            content=body["content"],
            labels=list(body.get("labels", [])),
            draft=draft,
            published_at=self.clock.now(),
            url=f"https://motionile.blogspot.com/2026/11/{quote(body['title'].lower().replace(' ', '-'))}.html",
        )
        self.posts[identifier] = post
        return reply(200, self.post_resource(post))

    def post_resource(self, post: Post) -> dict[str, Any]:
        resource: dict[str, Any] = {
            "id": post.id,
            "title": post.title,
            "status": "DRAFT" if post.draft else "LIVE",
            "published": instant(post.published_at),
            "updated": instant(post.published_at),
        }
        if not post.draft:
            resource["url"] = post.url
        return resource

    def list_posts(self, request: Req, blog_id: str) -> httpx.Response:
        granted = self.authenticated(request, BLOGGER_SCOPE)
        if isinstance(granted, httpx.Response):
            return granted
        items = [self.post_resource(post) for post in self.posts.values() if post.blog_id == blog_id]
        return reply(200, {"items": items})

    def read_post(self, request: Req, blog_id: str, post_id: str) -> httpx.Response:
        granted = self.authenticated(request, BLOGGER_SCOPE)
        if isinstance(granted, httpx.Response):
            return granted
        post = self.posts.get(post_id)
        if post is None or post.blog_id != blog_id:
            return google_error(404, "notFound", "Not Found", "NOT_FOUND")
        return reply(200, self.post_resource(post))
