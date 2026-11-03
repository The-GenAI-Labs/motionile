import json
import time
from dataclasses import dataclass

import httpx
from tests.fakes.platforms import articles, google, linkedin, meta, sites, tiktok, x
from tests.fakes.platforms.wire import FakePlatform, Outcome, reply, respond
from tests.fakes.platforms.world import PlatformWorld

from motionile.modules.publishing.domain import Platform

SUBJECTS = {
    Platform.YOUTUBE: "google-user",
    Platform.BLOGGER: "google-user",
    Platform.LINKEDIN: "member-1001",
    Platform.INSTAGRAM: "fb-user-1",
    Platform.FACEBOOK: "fb-user-1",
    Platform.THREADS: "threads-user-1",
    Platform.X: "x-user-1",
    Platform.TIKTOK: "tiktok-open-1",
}

INIT_OPERATIONS = {
    Platform.YOUTUBE: google.OP_INIT,
    Platform.LINKEDIN: linkedin.OP_INIT,
    Platform.INSTAGRAM: meta.OP_IG_CONTAINER,
    Platform.FACEBOOK: meta.OP_PAGE_START,
    Platform.THREADS: meta.OP_THREADS_CONTAINER,
    Platform.X: x.OP_INITIALIZE,
    Platform.TIKTOK: tiktok.OP_INIT,
    Platform.DEVTO: articles.OP_DEVTO_CREATE,
    Platform.HASHNODE: articles.OP_HASHNODE_PUBLISH,
    Platform.WORDPRESS: sites.OP_WORDPRESS_POST,
    Platform.GHOST: sites.OP_GHOST_POST,
    Platform.BLOGGER: google.OP_BLOG_POST,
}

CREATE_OPERATIONS = {
    **INIT_OPERATIONS,
    Platform.YOUTUBE: google.OP_CHUNK,
    Platform.LINKEDIN: linkedin.OP_POST,
    Platform.INSTAGRAM: meta.OP_IG_PUBLISH,
    Platform.FACEBOOK: meta.OP_PAGE_FINISH,
    Platform.THREADS: meta.OP_THREADS_PUBLISH,
    Platform.X: x.OP_POST,
    Platform.TIKTOK: tiktok.OP_STATUS,
}

VIDEO_PLATFORMS = [
    Platform.YOUTUBE,
    Platform.LINKEDIN,
    Platform.INSTAGRAM,
    Platform.FACEBOOK,
    Platform.THREADS,
    Platform.X,
    Platform.TIKTOK,
]
ARTICLE_PLATFORMS = [Platform.DEVTO, Platform.HASHNODE, Platform.WORDPRESS, Platform.GHOST, Platform.BLOGGER]


@dataclass(frozen=True, slots=True)
class Shaped:
    outcome: Outcome


def fake_of(world: PlatformWorld, platform: Platform) -> FakePlatform:
    return {
        Platform.YOUTUBE: world.google,
        Platform.BLOGGER: world.google,
        Platform.LINKEDIN: world.linkedin,
        Platform.INSTAGRAM: world.graph,
        Platform.FACEBOOK: world.graph,
        Platform.THREADS: world.threads,
        Platform.X: world.x,
        Platform.TIKTOK: world.tiktok,
        Platform.DEVTO: world.devto,
        Platform.HASHNODE: world.hashnode,
        Platform.WORDPRESS: world.wordpress,
        Platform.GHOST: world.ghost,
    }[platform]


def meta_error(code: int, message: str, *, headers: dict[str, str] | None = None, status: int = 400) -> Outcome:
    def build() -> httpx.Response | BaseException:
        body = {"error": {"message": message, "type": "OAuthException", "code": code, "fbtrace_id": "t"}}
        return reply(status, body, headers=headers)

    return build


def google_failure(status: int, reason: str, message: str) -> Outcome:
    def build() -> httpx.Response | BaseException:
        return google.google_error(status, reason, message)

    return build


def x_rate_limit(seconds: int) -> Outcome:
    def build() -> httpx.Response | BaseException:
        body = {"title": "Too Many Requests", "detail": "Too Many Requests", "type": "about:blank", "status": 429}
        return reply(429, body, headers={"x-rate-limit-reset": str(int(time.time()) + seconds)})

    return build


def usage_header(minutes: int) -> dict[str, str]:
    return {"x-business-use-case-usage": json.dumps({"1": [{"estimated_time_to_regain_access": minutes}]})}


def rate_limited(platform: Platform) -> Outcome:
    shapes: dict[Platform, Outcome] = {
        Platform.YOUTUBE: google_failure(403, "rateLimitExceeded", "Rate limit exceeded"),
        Platform.BLOGGER: google_failure(429, "rateLimitExceeded", "Rate limit exceeded"),
        Platform.LINKEDIN: respond(
            429, {"status": 429, "message": "Too many requests"}, headers={"retry-after": "120"}
        ),
        Platform.INSTAGRAM: meta_error(4, "Application request limit reached", headers=usage_header(7)),
        Platform.FACEBOOK: meta_error(32, "Page request limit reached", headers=usage_header(7)),
        Platform.THREADS: meta_error(17, "User request limit reached", headers=usage_header(7)),
        Platform.X: x_rate_limit(300),
        Platform.TIKTOK: respond(
            429, {"data": {}, "error": {"code": "rate_limit_exceeded", "message": "slow down", "log_id": "l"}}
        ),
        Platform.DEVTO: respond(429, {"error": "Rate limit reached", "status": 429}, headers={"retry-after": "120"}),
        Platform.HASHNODE: respond(429, {"message": "Too many requests"}, headers={"retry-after": "120"}),
        Platform.WORDPRESS: respond(
            429, {"code": "rate_limited", "message": "Slow down"}, headers={"retry-after": "120"}
        ),
        Platform.GHOST: respond(
            429,
            {"errors": [{"message": "Too many requests", "type": "TooManyRequestsError"}]},
            headers={"retry-after": "120"},
        ),
    }
    return shapes[platform]


def rejected(platform: Platform) -> Outcome:
    shapes: dict[Platform, Outcome] = {
        Platform.YOUTUBE: google_failure(400, "invalidVideoMetadata", "The metadata is invalid"),
        Platform.BLOGGER: google_failure(400, "invalid", "The post is invalid"),
        Platform.LINKEDIN: respond(400, {"status": 400, "code": "INVALID_VALUE_FOR_FIELD", "message": "Bad field"}),
        Platform.INSTAGRAM: meta_error(100, "Invalid parameter: caption"),
        Platform.FACEBOOK: meta_error(100, "Invalid parameter: description"),
        Platform.THREADS: meta_error(100, "Invalid parameter: text"),
        Platform.X: respond(
            400,
            {
                "title": "Invalid Request",
                "detail": "One or more parameters are invalid",
                "type": "https://api.twitter.com/2/problems/invalid-request",
                "status": 400,
            },
        ),
        Platform.TIKTOK: respond(
            400, {"data": {}, "error": {"code": "invalid_param", "message": "bad title", "log_id": "l"}}
        ),
        Platform.DEVTO: respond(422, {"error": "Title is too similar to an existing article", "status": 422}),
        Platform.HASHNODE: lambda: reply(
            200,
            {"errors": [{"message": "Title is invalid", "extensions": {"code": "BAD_USER_INPUT"}}], "data": None},
        ),
        Platform.WORDPRESS: respond(400, {"code": "rest_invalid_param", "message": "Invalid parameter(s): content"}),
        Platform.GHOST: respond(
            422, {"errors": [{"message": "Validation error, cannot save post.", "type": "ValidationError"}]}
        ),
    }
    return shapes[platform]


def revoke_at_platform(world: PlatformWorld, platform: Platform) -> None:
    if platform in SUBJECTS:
        credentials = {
            Platform.YOUTUBE: world.google.credentials,
            Platform.BLOGGER: world.google.credentials,
            Platform.LINKEDIN: world.linkedin.credentials,
            Platform.INSTAGRAM: world.graph.credentials,
            Platform.FACEBOOK: world.graph.credentials,
            Platform.THREADS: world.threads.credentials,
            Platform.X: world.x.credentials,
            Platform.TIKTOK: world.tiktok.credentials,
        }[platform]
        credentials.revoke_subject(SUBJECTS[platform])
        return
    if platform is Platform.DEVTO:
        world.devto.keys.clear()
    elif platform is Platform.HASHNODE:
        world.hashnode.tokens.clear()
    elif platform is Platform.WORDPRESS:
        world.wordpress.passwords.clear()
    else:
        world.ghost.keys.clear()


def created_posts(world: PlatformWorld, platform: Platform) -> int:
    counts = {
        Platform.YOUTUBE: lambda: len(world.google.videos),
        Platform.BLOGGER: lambda: len(world.google.posts),
        Platform.LINKEDIN: lambda: len(world.linkedin.posts),
        Platform.INSTAGRAM: lambda: len(world.graph.media),
        Platform.FACEBOOK: lambda: sum(1 for reel in world.graph.reels.values() if reel.published),
        Platform.THREADS: lambda: len(world.threads.posts),
        Platform.X: lambda: len(world.x.tweets),
        Platform.TIKTOK: lambda: sum(1 for item in world.tiktok.publishes.values() if len(item.data) >= item.total),
        Platform.DEVTO: lambda: len(world.devto.articles),
        Platform.HASHNODE: lambda: len(world.hashnode.posts),
        Platform.WORDPRESS: lambda: len(world.wordpress.posts),
        Platform.GHOST: lambda: len(world.ghost.posts),
    }
    return counts[platform]()
