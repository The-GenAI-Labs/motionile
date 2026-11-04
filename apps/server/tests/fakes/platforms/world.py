from tests.fakes.platforms.articles import DevtoFake, HashnodeFake
from tests.fakes.platforms.cdn import SignedMedia
from tests.fakes.platforms.google import GoogleFake
from tests.fakes.platforms.linkedin import LinkedInFake
from tests.fakes.platforms.meta import GraphFake, ThreadsFake
from tests.fakes.platforms.oauth import Consent
from tests.fakes.platforms.sites import GhostFake, WordpressFake
from tests.fakes.platforms.tiktok import TikTokFake
from tests.fakes.platforms.wire import FakeInternet
from tests.fakes.platforms.x import XFake

from motionile.core.clock import Clock
from motionile.core.resources import Resources
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.oauth import redirect_uri_for
from motionile.modules.publishing.providers import ProviderRegistry

REDIRECT_BASE = "https://api.motionile.test"
WORDPRESS_HOST = "blog.example.com"
GHOST_HOST = "ghost.example.com"


def callback_uri(platform: Platform) -> str:
    return redirect_uri_for(REDIRECT_BASE, platform)


class PlatformWorld:
    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.internet = FakeInternet()
        self.cdn = SignedMedia(clock)
        self.google = self.internet.mount(
            GoogleFake(clock, redirect_uris=frozenset({callback_uri(Platform.YOUTUBE), callback_uri(Platform.BLOGGER)}))
        )
        self.linkedin = self.internet.mount(
            LinkedInFake(
                clock,
                redirect_uri=callback_uri(Platform.LINKEDIN),
                pages_redirect_uri=callback_uri(Platform.LINKEDIN),
            )
        )
        self.graph = self.internet.mount(
            GraphFake(
                clock,
                self.cdn,
                redirect_uris=frozenset({callback_uri(Platform.FACEBOOK), callback_uri(Platform.INSTAGRAM)}),
            )
        )
        self.threads = self.internet.mount(ThreadsFake(clock, self.cdn, redirect_uri=callback_uri(Platform.THREADS)))
        self.x = self.internet.mount(XFake(clock, redirect_uri=callback_uri(Platform.X)))
        self.tiktok = self.internet.mount(TikTokFake(clock, redirect_uri=callback_uri(Platform.TIKTOK)))
        self.devto = self.internet.mount(DevtoFake(clock))
        self.hashnode = self.internet.mount(HashnodeFake(clock))
        self.wordpress = self.internet.mount(WordpressFake(clock, WORDPRESS_HOST))
        self.ghost = self.internet.mount(GhostFake(clock, GHOST_HOST))

    def install(self, resources: Resources, registry: ProviderRegistry) -> None:
        for platform in Platform:
            if not registry.has(platform):
                continue
            descriptor = registry.descriptor(platform)
            resources.provider_clients[f"publishing.{platform.value}"] = self.internet.client(descriptor.allowed_hosts)

    def secrets(self) -> list[str]:
        return [value for value in self.internet.issued_secrets() if len(value) >= 16]

    def authorize(
        self,
        platform: Platform,
        url: str,
        *,
        subject: str | None = None,
        granted: tuple[str, ...] | None = None,
        pages: bool = False,
    ) -> Consent:
        if platform in {Platform.YOUTUBE, Platform.BLOGGER}:
            return self.google.authorize(url, subject or "google-user", granted)
        if platform is Platform.LINKEDIN:
            return self.linkedin.authorize(url, subject or "member-1001", granted, pages=pages)
        if platform in {Platform.FACEBOOK, Platform.INSTAGRAM}:
            return self.graph.authorize(url, subject or "fb-user-1", granted)
        if platform is Platform.THREADS:
            return self.threads.authorize(url, subject or "threads-user-1", granted)
        if platform is Platform.X:
            return self.x.authorize(url, subject or "x-user-1", granted)
        if platform is Platform.TIKTOK:
            return self.tiktok.authorize(url, subject or "tiktok-open-1", granted)
        raise AssertionError(f"{platform.value} does not use OAuth")
