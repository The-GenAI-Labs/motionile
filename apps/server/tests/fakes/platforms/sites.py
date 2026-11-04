import base64
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx
import jwt
from tests.fakes.platforms.wire import FakePlatform, Handler, Req, instant, reply

from motionile.core.clock import Clock

WORDPRESS_USER = "editor"
WORDPRESS_PASSWORD = "abcd EFGH 1234 ijkl MNOP 5678"  # noqa: S105
GHOST_KEY_ID = "64a1b2c3d4e5f6a7b8c9d0e1"
GHOST_SECRET = "a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f90"  # noqa: S105
GHOST_KEY = f"{GHOST_KEY_ID}:{GHOST_SECRET}"
OP_WORDPRESS_POST = "wordpress.post"
OP_WORDPRESS_LIST = "wordpress.list"
OP_GHOST_POST = "ghost.post"
OP_GHOST_LIST = "ghost.list"


@dataclass(slots=True)
class WordpressPost:
    id: int
    title: str
    content: str
    status: str
    tags: list[int]
    featured_media: int | None
    created_at: datetime
    link: str


class WordpressFake(FakePlatform):
    label = "wordpress"

    def __init__(self, clock: Clock, host: str = "blog.example.com") -> None:
        super().__init__(clock)
        self.host = host
        self.hosts = (host,)
        self.passwords: dict[str, str] = {WORDPRESS_USER: WORDPRESS_PASSWORD}
        self.posts: list[WordpressPost] = []
        self.tags: dict[int, str] = {}
        self.media: list[bytes] = []
        self.rest_namespaces = ["oembed/1.0", "wp/v2"]
        self.advertised_root: str | None = None
        self.can_edit = True
        self.register()

    def issued_secrets(self) -> list[str]:
        return list(self.passwords.values())

    def register(self) -> None:
        add = self.router.add
        base = "/wp-json/wp/v2"
        add("HEAD", "/", self.advertise)
        add("GET", "/wp-json/", self.index)
        add("GET", f"{base}/users/me", self.authed(self.profile))
        add("GET", f"{base}/tags", self.authed(self.tags_route))
        add("POST", f"{base}/tags", self.authed(self.tags_route))
        add("POST", f"{base}/media", self.authed(self.upload_media))
        add("POST", f"{base}/posts", self.authed(self.create), operation=OP_WORDPRESS_POST)
        add("GET", f"{base}/posts", self.authed(self.listing), operation=OP_WORDPRESS_LIST)
        add("GET", f"{base}/posts/{{post}}", self.authed(self.read))

    def advertise(self, request: Req) -> httpx.Response:
        del request
        root = self.advertised_root or f"https://{self.host}/wp-json/"
        return reply(200, headers={"link": f'<{root}>; rel="https://api.w.org/"'})

    def index(self, request: Req) -> httpx.Response:
        del request
        return reply(
            200,
            {
                "name": "Motionile Blog",
                "namespaces": self.rest_namespaces,
                "authentication": {"application-passwords": {"endpoints": {"authorization": "x"}}},
            },
        )

    def authed(self, handler: Callable[[Req, str], httpx.Response]) -> Handler:
        def wrapped(request: Req) -> httpx.Response:
            header = request.headers.get("authorization", "")
            decoded = ""
            if header.startswith("Basic "):
                decoded = base64.b64decode(header.removeprefix("Basic ")).decode()
            username, _, password = decoded.partition(":")
            if self.passwords.get(username) != password or not password:
                return reply(
                    401,
                    {
                        "code": "incorrect_password",
                        "message": "The provided password is an invalid application password.",
                    },
                )
            return handler(request, username)

        return wrapped

    def upload_media(self, request: Req, username: str) -> httpx.Response:
        del username
        self.media.append(request.body)
        return reply(201, {"id": 500 + len(self.media)})

    def profile(self, request: Req, username: str) -> httpx.Response:
        del request
        return reply(
            200,
            {
                "id": 7,
                "name": "Editor",
                "slug": username,
                "avatar_urls": {"96": "https://secure.gravatar.example/editor.png"},
                "capabilities": {"edit_posts": self.can_edit, "publish_posts": self.can_edit, "upload_files": True},
            },
        )

    def tags_route(self, request: Req, username: str) -> httpx.Response:
        del username
        if request.method == "GET":
            wanted = request.query.get("search", "").casefold()
            found = [{"id": key, "name": value} for key, value in self.tags.items() if value.casefold() == wanted]
            return reply(200, found)
        name = request.json()["name"]
        identifier = 100 + len(self.tags)
        self.tags[identifier] = name
        return reply(201, {"id": identifier, "name": name})

    def create(self, request: Req, username: str) -> httpx.Response:
        del username
        body = request.json()
        identifier = 300 + len(self.posts)
        post = WordpressPost(
            id=identifier,
            title=body["title"],
            content=body["content"],
            status=body["status"],
            tags=list(body.get("tags", [])),
            featured_media=body.get("featured_media"),
            created_at=self.clock.now(),
            link=f"https://{self.host}/?p={identifier}",
        )
        self.posts.append(post)
        return reply(201, self.resource(post))

    @staticmethod
    def resource(post: WordpressPost) -> dict[str, Any]:
        return {
            "id": post.id,
            "link": post.link,
            "status": post.status,
            "title": {"raw": post.title, "rendered": post.title},
            "date_gmt": instant(post.created_at),
            "modified_gmt": instant(post.created_at),
        }

    def listing(self, request: Req, username: str) -> httpx.Response:
        del username
        search = request.query.get("search", "")
        return reply(200, [self.resource(post) for post in reversed(self.posts) if search in post.title])

    def read(self, request: Req, username: str) -> httpx.Response:
        del username
        identifier = request.params["post"]
        found = next((post for post in self.posts if str(post.id) == identifier), None)
        if found is None:
            return reply(404, {"code": "rest_post_invalid_id", "message": "Invalid post ID."})
        return reply(200, self.resource(found))


@dataclass(slots=True)
class GhostPost:
    id: str
    title: str
    html: str
    status: str
    tags: list[Any]
    canonical_url: str | None
    feature_image: str | None
    created_at: datetime
    url: str


class GhostFake(FakePlatform):
    label = "ghost"

    def __init__(self, clock: Clock, host: str = "ghost.example.com") -> None:
        super().__init__(clock)
        self.host = host
        self.hosts = (host,)
        self.keys: dict[str, str] = {GHOST_KEY_ID: GHOST_SECRET}
        self.version = "6.0.1"
        self.posts: list[GhostPost] = []
        self.images: list[bytes] = []
        self.register()

    def issued_secrets(self) -> list[str]:
        return [f"{key}:{secret}" for key, secret in self.keys.items()]

    def register(self) -> None:
        add = self.router.add
        base = "/ghost/api/admin"
        add("GET", f"{base}/site/", self.site)
        add("POST", f"{base}/posts/", self.authed(self.create), operation=OP_GHOST_POST)
        add("GET", f"{base}/posts/", self.authed(self.listing), operation=OP_GHOST_LIST)
        add("POST", f"{base}/images/upload/", self.authed(self.upload_image))

    def site(self, request: Req) -> httpx.Response:
        del request
        return reply(
            200,
            {
                "site": {
                    "title": "Motionile Ghost",
                    "url": f"https://{self.host}/",
                    "version": self.version,
                    "icon": f"https://{self.host}/favicon.png",
                }
            },
        )

    def authed(self, handler: Handler) -> Handler:
        def wrapped(request: Req) -> httpx.Response:
            failure = self.verify(request)
            return failure if failure is not None else handler(request)

        return wrapped

    def verify(self, request: Req) -> httpx.Response | None:
        header = request.headers.get("authorization", "")
        token = header.removeprefix("Ghost ") if header.startswith("Ghost ") else ""
        try:
            kid = jwt.get_unverified_header(token).get("kid", "")
            secret = self.keys[kid]
            jwt.decode(token, bytes.fromhex(secret), algorithms=["HS256"], audience="/admin/")
        except (jwt.PyJWTError, KeyError, ValueError):
            return reply(
                401,
                {
                    "errors": [
                        {"message": "Invalid token", "type": "UnauthorizedError", "errorType": "UnauthorizedError"}
                    ]
                },
            )
        return None

    def create(self, request: Req) -> httpx.Response:
        body = request.json()["posts"][0]
        identifier = secrets.token_hex(12)
        post = GhostPost(
            id=identifier,
            title=body["title"],
            html=body["html"],
            status=body["status"],
            tags=list(body.get("tags", [])),
            canonical_url=body.get("canonical_url"),
            feature_image=body.get("feature_image"),
            created_at=self.clock.now(),
            url=f"https://{self.host}/post-{identifier}/",
        )
        self.posts.append(post)
        return reply(201, {"posts": [self.resource(post)]})

    @staticmethod
    def resource(post: GhostPost) -> dict[str, Any]:
        return {
            "id": post.id,
            "title": post.title,
            "url": post.url,
            "status": post.status,
            "created_at": instant(post.created_at),
            "updated_at": instant(post.created_at),
        }

    def listing(self, request: Req) -> httpx.Response:
        del request
        return reply(200, {"posts": [self.resource(post) for post in reversed(self.posts)]})

    def upload_image(self, request: Req) -> httpx.Response:
        parts = request.multipart()
        self.images.append(parts[0].data)
        return reply(201, {"images": [{"url": f"https://{self.host}/content/images/cover-{len(self.images)}.png"}]})


class RedirectingFake(FakePlatform):
    label = "redirector"

    def __init__(self, clock: Clock, host: str, target: str, status: int = 302) -> None:
        super().__init__(clock)
        self.hosts = (host,)
        self.target = target
        self.status = status

    def route(self, request: Req) -> httpx.Response:
        del request
        return reply(self.status, headers={"location": self.target})


class SinkFake(FakePlatform):
    label = "sink"

    def __init__(self, clock: Clock, host: str) -> None:
        super().__init__(clock)
        self.hosts = (host,)

    def route(self, request: Req) -> httpx.Response:
        del request
        return reply(200, {})
