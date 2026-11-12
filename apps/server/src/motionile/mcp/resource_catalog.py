import json
import re
from dataclasses import dataclass
from functools import cache
from typing import Final
from uuid import UUID

from mcp.shared.exceptions import MCPError
from mcp_types import INVALID_PARAMS, ReadResourceResult, Resource, ResourceTemplate, TextResourceContents
from pydantic import BaseModel, JsonValue

from motionile.core.errors import AppError
from motionile.engine.ai.storyboard_v3 import StoryboardV3
from motionile.mcp.context import Runtime
from motionile.mcp.models.skills import SkillDocument
from motionile.mcp.principal import McpPrincipal
from motionile.mcp.scopes import (
    CATALOG_READ,
    PUBLISHING_READ,
    SKILLS_READ,
    VIDEOS_READ,
)
from motionile.mcp.ui.resources import APP_MIME_TYPE, UI_BY_URI, UI_RESOURCES, resource_ui_meta, ui_document

CONTRACT_URI: Final = "motionile://contract/runtime@1"
CONTRACT_V1_2_URI: Final = "motionile://contract/runtime@1.2"
STORYBOARD_SCHEMA_URI: Final = "motionile://schemas/storyboard@2"
STORYBOARD_V3_SCHEMA_URI: Final = "motionile://schemas/storyboard@3"
SCHEMA_DIALECT: Final = "https://json-schema.org/draft/2020-12/schema"
SCENE_MODULE_SCHEMA_URI: Final = "motionile://schemas/scene-module@1"
SCENE_MODULE_V2_SCHEMA_URI: Final = "motionile://schemas/scene-module@2"
STYLES_URI: Final = "motionile://styles"
JSON: Final = "application/json"
SCHEMA_JSON: Final = "application/schema+json"
MARKDOWN: Final = "text/markdown"
STATIC_TTL_MS: Final = 3_600_000
PRIVATE_TTL_MS: Final = 60_000
SLUG: Final = r"[a-z0-9]+(?:-[a-z0-9]+)*"
SKILL_PATTERN: Final = re.compile(rf"^motionile://skills/({SLUG})$")
TOPIC_PATTERN: Final = re.compile(rf"^motionile://topics/({SLUG})/({SLUG})/({SLUG})$")
VIDEO_PATTERN: Final = re.compile(r"^motionile://videos/([0-9a-fA-F-]{36})$")
PUBLICATION_PATTERN: Final = re.compile(r"^motionile://publications/([0-9a-fA-F-]{36})$")
UNPUBLISHED_SUMMARY: Final = "A public summary of this built-in skill has not been published yet."


@dataclass(frozen=True)
class Read:
    text: str
    mime_type: str
    public: bool = False


STATIC_RESOURCES: Final = (
    (CONTRACT_URI, "runtime-contract", "Runtime contract runtime@1", MARKDOWN, SKILLS_READ),
    (STORYBOARD_SCHEMA_URI, "storyboard-schema", "Storyboard schema storyboard@2", SCHEMA_JSON, SKILLS_READ),
    (
        STORYBOARD_V3_SCHEMA_URI,
        "storyboard-v3-schema",
        "Storyboard schema storyboard@3 (video types, claims, scene media) used by Motionile AI videos",
        SCHEMA_JSON,
        SKILLS_READ,
    ),
    (SCENE_MODULE_SCHEMA_URI, "scene-module-schema", "Scene module schema scene-module@1", SCHEMA_JSON, SKILLS_READ),
    (
        CONTRACT_V1_2_URI,
        "runtime-contract-v1-2",
        "Runtime contract runtime@1.2 (registry libraries and components)",
        MARKDOWN,
        SKILLS_READ,
    ),
    (
        SCENE_MODULE_V2_SCHEMA_URI,
        "scene-module-v2-schema",
        "Scene module schema scene-module@2 (libraries and components)",
        SCHEMA_JSON,
        SKILLS_READ,
    ),
    (STYLES_URI, "styles", "Video styles", JSON, SKILLS_READ),
)
TEMPLATES: Final = (
    (
        "motionile://skills/{slug}",
        "skill",
        "A skill: the full text of your own, the public summary of a built-in one",
        MARKDOWN,
        SKILLS_READ,
    ),
    (
        "motionile://topics/{category}/{subcategory}/{topic}",
        "topic",
        "A catalog topic",
        JSON,
        CATALOG_READ,
    ),
    ("motionile://videos/{id}", "video", "One of your videos; subscribable for status changes", JSON, VIDEOS_READ),
    (
        "motionile://publications/{id}",
        "publication",
        "One of your publications; subscribable for status changes",
        JSON,
        PUBLISHING_READ,
    ),
)


class ResourceNotFoundError(Exception):
    pass


def required_scope(uri: str) -> str | None:
    if uri in UI_BY_URI:
        return None
    for static_uri, _, _, _, scope in STATIC_RESOURCES:
        if uri == static_uri:
            return scope
    patterns = (
        (SKILL_PATTERN, SKILLS_READ),
        (TOPIC_PATTERN, CATALOG_READ),
        (VIDEO_PATTERN, VIDEOS_READ),
        (PUBLICATION_PATTERN, PUBLISHING_READ),
    )
    return next((scope for pattern, scope in patterns if pattern.fullmatch(uri)), None)


@cache
def storyboard_v3_schema() -> str:
    schema = StoryboardV3.model_json_schema(by_alias=True, mode="validation")
    return json.dumps({"$schema": SCHEMA_DIALECT, "$id": STORYBOARD_V3_SCHEMA_URI, **schema})


def skill_markdown(skill: SkillDocument) -> str:
    if skill.content is not None:
        return skill.content
    return "\n\n".join((f"# {skill.name}", skill.description, UNPUBLISHED_SUMMARY)) + "\n"


def json_or_none(document: dict[str, JsonValue] | None) -> str | None:
    return None if document is None else json.dumps(document)


def dumped(model: BaseModel) -> str:
    return model.model_dump_json(by_alias=True)


class ResourceCatalog:
    def __init__(self, runtime: Runtime, media_origin: str | None) -> None:
        self._runtime = runtime
        self._media_origin = media_origin

    def resources(self, principal: McpPrincipal) -> list[Resource]:
        listed = [
            Resource(uri=uri, name=name, title=title, mime_type=mime)
            for uri, name, title, mime, scope in STATIC_RESOURCES
            if scope in principal.scopes
        ]
        listed.extend(
            Resource(
                uri=item.uri,
                name=item.name,
                title=item.title,
                description=item.description,
                mime_type=APP_MIME_TYPE,
                _meta=resource_ui_meta(self._media_origin),
            )
            for item in UI_RESOURCES
        )
        return listed

    def templates(self, principal: McpPrincipal) -> list[ResourceTemplate]:
        return [
            ResourceTemplate(uri_template=template, name=name, description=description, mime_type=mime)
            for template, name, description, mime, scope in TEMPLATES
            if scope in principal.scopes
        ]

    async def read(self, principal: McpPrincipal, uri: str) -> ReadResourceResult:
        scope = required_scope(uri)
        if (scope is not None and scope not in principal.scopes) or (scope is None and uri not in UI_BY_URI):
            raise MCPError(INVALID_PARAMS, f"Resource not found: {uri}")
        try:
            found = await self._read(principal, uri)
        except (AppError, ResourceNotFoundError):
            raise MCPError(INVALID_PARAMS, f"Resource not found: {uri}") from None
        meta = resource_ui_meta(self._media_origin) if found.mime_type == APP_MIME_TYPE else None
        return ReadResourceResult(
            contents=[TextResourceContents(uri=uri, mime_type=found.mime_type, text=found.text, _meta=meta)],
            ttl_ms=STATIC_TTL_MS if found.public else PRIVATE_TTL_MS,
            cache_scope="public" if found.public else "private",
        )

    async def _read(self, principal: McpPrincipal, uri: str) -> Read:
        backends = self._runtime.backends
        if uri in UI_BY_URI:
            return Read(ui_document(uri), APP_MIME_TYPE, public=True)
        static = self._static(uri)
        if static is not None:
            return static
        if uri == STYLES_URI:
            styles = await backends.skills.styles(principal.user_id)
            return Read(json.dumps([style.model_dump(mode="json", by_alias=True) for style in styles]), JSON)
        return await self._templated(principal, uri)

    def _static(self, uri: str) -> Read | None:
        if uri == STORYBOARD_V3_SCHEMA_URI:
            return Read(storyboard_v3_schema(), SCHEMA_JSON, public=True)
        guide = self._runtime.backends.skills.authoring_guide()
        documents: dict[str, tuple[str | None, str]] = {
            CONTRACT_URI: (guide.runtime_contract, MARKDOWN),
            CONTRACT_V1_2_URI: (guide.runtime_one_two_contract, MARKDOWN),
            STORYBOARD_SCHEMA_URI: (json_or_none(guide.storyboard_schema), SCHEMA_JSON),
            SCENE_MODULE_SCHEMA_URI: (json_or_none(guide.scene_module_schema), SCHEMA_JSON),
            SCENE_MODULE_V2_SCHEMA_URI: (json_or_none(guide.scene_module_v2_schema), SCHEMA_JSON),
        }
        text, mime_type = documents.get(uri, (None, MARKDOWN))
        return None if text is None else Read(text, mime_type, public=True)

    async def _templated(self, principal: McpPrincipal, uri: str) -> Read:
        backends = self._runtime.backends
        if match := SKILL_PATTERN.fullmatch(uri):
            return Read(skill_markdown(await backends.skills.skill(principal.user_id, match.group(1))), MARKDOWN)
        if match := TOPIC_PATTERN.fullmatch(uri):
            return Read(dumped(await backends.catalog.topic(*match.groups())), JSON)
        if match := VIDEO_PATTERN.fullmatch(uri):
            return Read(dumped(await backends.videos.get(principal.user_id, UUID(match.group(1)))), JSON)
        if match := PUBLICATION_PATTERN.fullmatch(uri):
            return Read(dumped(await backends.publishing.get(principal.user_id, UUID(match.group(1)))), JSON)
        raise ResourceNotFoundError
