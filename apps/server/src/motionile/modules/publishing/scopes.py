from collections.abc import Mapping

from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.exceptions import UnknownVariantError

DEFAULT_VARIANT = "default"
PAGES_VARIANT = "pages"

OAUTH_SCOPES: Mapping[Platform, Mapping[str, tuple[str, ...]]] = {
    Platform.YOUTUBE: {
        DEFAULT_VARIANT: (
            "https://www.googleapis.com/auth/youtube.upload",
            "https://www.googleapis.com/auth/youtube.readonly",
        )
    },
    Platform.BLOGGER: {DEFAULT_VARIANT: ("https://www.googleapis.com/auth/blogger",)},
    Platform.LINKEDIN: {
        DEFAULT_VARIANT: ("openid", "profile", "w_member_social"),
        PAGES_VARIANT: ("rw_organization_admin", "w_organization_social", "r_organization_social"),
    },
    Platform.INSTAGRAM: {
        DEFAULT_VARIANT: ("instagram_basic", "instagram_content_publish", "pages_show_list", "pages_read_engagement")
    },
    Platform.FACEBOOK: {DEFAULT_VARIANT: ("pages_show_list", "pages_read_engagement", "pages_manage_posts")},
    Platform.THREADS: {DEFAULT_VARIANT: ("threads_basic", "threads_content_publish")},
    Platform.X: {
        DEFAULT_VARIANT: ("tweet.read", "tweet.write", "users.read", "media.write", "offline.access"),
    },
    Platform.TIKTOK: {DEFAULT_VARIANT: ("user.info.basic", "video.publish")},
}


def scopes_for(platform: Platform, variant: str = DEFAULT_VARIANT) -> tuple[str, ...]:
    variants = OAUTH_SCOPES.get(platform)
    if variants is None or variant not in variants:
        raise UnknownVariantError
    return variants[variant]


def client_key_for(platform: Platform, variant: str = DEFAULT_VARIANT) -> str:
    if platform is Platform.LINKEDIN and variant == PAGES_VARIANT:
        return "linkedin_pages"
    if platform is Platform.INSTAGRAM:
        return Platform.FACEBOOK.value
    return platform.value
