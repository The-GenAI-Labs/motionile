import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx
from tests.fakes.platforms.wire import FakePlatform, Req, instant, reply

from motionile.core.clock import Clock

DEVTO_KEY = "devto-api-key-for-tests-7f3a9c1e5b2d"
HASHNODE_TOKEN = "hashnode-access-token-for-tests-4c8d2e6a"  # noqa: S105
HASHNODE_PUBLICATION = "5f9c0a1b2c3d4e5f6a7b8c9d"
OP_DEVTO_CREATE = "devto.create"
OP_DEVTO_LIST = "devto.list"
OP_HASHNODE_PUBLISH = "hashnode.publish"
OP_HASHNODE_RECENT = "hashnode.recent"


@dataclass(slots=True)
class DevtoArticle:
    id: int
    title: str
    body_markdown: str
    published: bool
    tags: list[str]
    canonical_url: str | None
    main_image: str | None
    created_at: datetime
    url: str


class DevtoFake(FakePlatform):
    label = "devto"

    def __init__(self, clock: Clock) -> None:
        super().__init__(clock)
        self.hosts = ("dev.to",)
        self.keys: dict[str, int] = {DEVTO_KEY: 4242}
        self.articles: list[DevtoArticle] = []
        self.username = "motionile_dev"

    def issued_secrets(self) -> list[str]:
        return list(self.keys)

    def route(self, request: Req) -> httpx.Response:
        user = self.keys.get(request.headers.get("api-key", ""))
        if user is None:
            return reply(401, {"error": "unauthorized", "status": 401})
        if request.path == "/api/users/me" and request.method == "GET":
            return reply(
                200,
                {
                    "id": user,
                    "username": self.username,
                    "name": "Motionile Dev",
                    "profile_image": "https://media.dev.to/avatar.png",
                },
            )
        if request.path == "/api/articles" and request.method == "POST":
            return self.guarded(OP_DEVTO_CREATE, lambda: self.create(request))
        if request.path == "/api/articles/me/all" and request.method == "GET":
            return self.guarded(OP_DEVTO_LIST, self.listing)
        return self.unrouted(request)

    def create(self, request: Req) -> httpx.Response:
        article = request.json()["article"]
        if not article.get("title"):
            return reply(422, {"error": "Title can't be blank", "status": 422})
        tags = [item for item in article.get("tags", "").split(",") if item]
        if len(tags) > 4:
            return reply(422, {"error": "Tag list exceed the maximum of 4 tags", "status": 422})
        identifier = 9000 + len(self.articles)
        created = DevtoArticle(
            id=identifier,
            title=article["title"],
            body_markdown=article["body_markdown"],
            published=bool(article["published"]),
            tags=tags,
            canonical_url=article.get("canonical_url"),
            main_image=article.get("main_image"),
            created_at=self.clock.now(),
            url=f"https://dev.to/{self.username}/post-{identifier}",
        )
        self.articles.append(created)
        return reply(201, self.resource(created))

    def resource(self, article: DevtoArticle) -> dict[str, Any]:
        return {
            "id": article.id,
            "title": article.title,
            "url": article.url,
            "published": article.published,
            "created_at": instant(article.created_at),
        }

    def listing(self) -> httpx.Response:
        return reply(200, [self.resource(article) for article in reversed(self.articles)])


@dataclass(slots=True)
class HashnodePost:
    id: str
    title: str
    content: str
    published: bool
    tags: list[Any]
    original_url: str | None
    created_at: datetime


class HashnodeFake(FakePlatform):
    label = "hashnode"

    def __init__(self, clock: Clock) -> None:
        super().__init__(clock)
        self.hosts = ("gql-beta.hashnode.com",)
        self.tokens = {HASHNODE_TOKEN}
        self.publications = [
            {"id": HASHNODE_PUBLICATION, "title": "Motionile Blog", "url": "https://motionile.hashnode.dev"}
        ]
        self.posts: list[HashnodePost] = []
        self.pro = True
        self.markers: list[tuple[str, Callable[[dict[str, Any]], httpx.Response]]] = [
            ("publishPost", self.publish_live),
            ("createDraft", self.publish_draft),
            ("posts(first", self.recent_posts),
            ("publication(id", self.publication_by_id),
            ("me {", self.profile_of_viewer),
        ]

    def issued_secrets(self) -> list[str]:
        return list(self.tokens)

    def route(self, request: Req) -> httpx.Response:
        if (request.path, request.method) != ("/", "POST"):
            return self.unrouted(request)
        if (request.bearer or "").strip() not in self.tokens:
            return self.graphql_error("You are not logged in.", "UNAUTHENTICATED")
        body = request.json()
        query: str = body["query"]
        variables: dict[str, Any] = body.get("variables", {})
        handler = next((handle for marker, handle in self.markers if marker in query), None)
        return handler(variables) if handler is not None else self.unrouted(request)

    def publish_live(self, variables: dict[str, Any]) -> httpx.Response:
        return self.guarded(OP_HASHNODE_PUBLISH, lambda: self.publish(variables["input"], published=True))

    def publish_draft(self, variables: dict[str, Any]) -> httpx.Response:
        return self.guarded(OP_HASHNODE_PUBLISH, lambda: self.publish(variables["input"], published=False))

    def recent_posts(self, variables: dict[str, Any]) -> httpx.Response:
        return self.guarded(OP_HASHNODE_RECENT, lambda: self.recent(variables["id"]))

    def publication_by_id(self, variables: dict[str, Any]) -> httpx.Response:
        return self.publication(variables["id"])

    def profile_of_viewer(self, variables: dict[str, Any]) -> httpx.Response:
        del variables
        return self.profile()

    @staticmethod
    def graphql_error(message: str, code: str) -> httpx.Response:
        return reply(200, {"errors": [{"message": message, "extensions": {"code": code}}], "data": None})

    def profile(self) -> httpx.Response:
        edges = [{"node": item} for item in self.publications]
        return reply(
            200,
            {
                "data": {
                    "me": {
                        "id": "user-1",
                        "username": "motionile",
                        "name": "Motionile",
                        "profilePicture": "https://cdn.hashnode.example/me.png",
                        "publications": {"edges": edges},
                    }
                }
            },
        )

    def publication(self, identifier: str) -> httpx.Response:
        found = next((item for item in self.publications if item["id"] == identifier), None)
        if found is None:
            return self.graphql_error("Publication not found", "NOT_FOUND")
        if not self.pro:
            return self.graphql_error("This feature requires a Pro plan", "FORBIDDEN")
        return reply(200, {"data": {"publication": found}})

    def publish(self, values: dict[str, Any], *, published: bool) -> httpx.Response:
        if not self.pro:
            return self.graphql_error("Publishing through the API requires a Pro plan", "FORBIDDEN")
        identifier = secrets.token_hex(12)
        post = HashnodePost(
            id=identifier,
            title=values["title"],
            content=values["contentMarkdown"],
            published=published,
            tags=list(values.get("tags", [])),
            original_url=values.get("originalArticleURL"),
            created_at=self.clock.now(),
        )
        self.posts.append(post)
        if published:
            node = {
                "id": identifier,
                "slug": "post",
                "url": f"https://motionile.hashnode.dev/{identifier}",
                "title": post.title,
            }
            return reply(200, {"data": {"publishPost": {"post": node}}})
        return reply(200, {"data": {"createDraft": {"draft": {"id": identifier, "slug": "post", "title": post.title}}}})

    def recent(self, publication: str) -> httpx.Response:
        del publication
        live = [
            {
                "node": {
                    "id": post.id,
                    "title": post.title,
                    "url": f"https://motionile.hashnode.dev/{post.id}",
                    "publishedAt": instant(post.created_at),
                    "canonicalUrl": post.original_url,
                }
            }
            for post in reversed(self.posts)
            if post.published
        ]
        drafts = [
            {"node": {"id": post.id, "title": post.title, "updatedAt": instant(post.created_at)}}
            for post in reversed(self.posts)
            if not post.published
        ]
        return reply(200, {"data": {"publication": {"posts": {"edges": live}, "drafts": {"edges": drafts}}}})
