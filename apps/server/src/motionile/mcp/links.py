from dataclasses import dataclass
from urllib.parse import quote
from uuid import UUID

VIDEO_URI_PREFIX = "motionile://videos/"
PUBLICATION_URI_PREFIX = "motionile://publications/"
SKILL_URI_PREFIX = "motionile://skills/"


def video_uri(video_id: UUID | str) -> str:
    return f"{VIDEO_URI_PREFIX}{video_id}"


def publication_uri(publication_id: UUID | str) -> str:
    return f"{PUBLICATION_URI_PREFIX}{publication_id}"


def skill_uri(slug: str) -> str:
    return f"{SKILL_URI_PREFIX}{slug}"


@dataclass(frozen=True)
class WebLinks:
    web_origin: str

    def _url(self, path: str) -> str:
        return f"{self.web_origin.rstrip('/')}{path}"

    @property
    def credits(self) -> str:
        return self._url("/billing/credits")

    @property
    def integrations(self) -> str:
        return self._url("/settings/integrations")

    @property
    def memories(self) -> str:
        return self._url("/settings/memory")

    @property
    def accounts(self) -> str:
        return self._url("/settings/connections")

    @property
    def brand(self) -> str:
        return self._url("/brand")

    def brand_profile(self, profile_id: UUID | str) -> str:
        return self._url(f"/brand/{profile_id}")

    @property
    def documentation(self) -> str:
        return self._url("/integrations/mcp")

    def video(self, video_id: UUID | str) -> str:
        return self._url(f"/jobs/{video_id}")

    def publication(self, publication_id: UUID | str) -> str:
        return self._url(f"/publications/{publication_id}")

    def studio_project(self, project_id: UUID | str) -> str:
        return self._url(f"/studio/{project_id}")

    def composer(self, video_id: UUID | str, publication_id: UUID | str) -> str:
        return self._url(f"/publish/{video_id}?publication={publication_id}")

    def explore(self, category: str, subcategory: str, topic: str) -> str:
        return self._url(f"/explore/{quote(category)}/{quote(subcategory)}/{quote(topic)}")

    def confirmation(self, token: str) -> str:
        return self._url(f"/confirm/mcp/{quote(token, safe='')}")
