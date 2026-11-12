import asyncio
from typing import Final
from uuid import UUID

from motionile.core.resources import Resources
from motionile.engine.ai.byom import (
    RUNTIME_VERSION,
    component_catalog,
    guide_text,
    library_registry,
    library_selection_text,
    runtime_contract,
    runtime_one_two_contract,
    scene_module_schema,
    scene_module_v2_schema,
    storyboard_schema,
)
from motionile.engine.ai.formats import DEFAULT_VIDEO_TYPE, FORMAT_SLUGS, FormatSpec
from motionile.engine.ai.ports import SkillLayer
from motionile.engine.ai.skills import shipped_format_specs
from motionile.mcp.links import skill_uri
from motionile.mcp.models.skills import (
    AuthoringGuide,
    FormatItem,
    FormatList,
    SkillDocument,
    SkillItem,
    SkillList,
    StyleItem,
    StylePalette,
)
from motionile.mcp.resource_catalog import (
    CONTRACT_URI,
    CONTRACT_V1_2_URI,
    SCENE_MODULE_SCHEMA_URI,
    SCENE_MODULE_V2_SCHEMA_URI,
    STORYBOARD_SCHEMA_URI,
)
from motionile.modules.skills import (
    PublicSkillSummaries,
    SkillNotFoundError,
    build_skill_catalog,
    user_skills_service_for,
)

PALETTE_KEYS: Final = ("--mo-bg", "--mo-surface", "--mo-text", "--mo-accent")
SLUG_SCAN_PAGE: Final = 100
SLUG_SCAN_PAGES: Final = 5


def palette_of(values: dict[str, str]) -> StylePalette | None:
    if not all(key in values for key in PALETTE_KEYS):
        return None
    return StylePalette(
        background=values["--mo-bg"],
        surface=values["--mo-surface"],
        text=values["--mo-text"],
        accent=values["--mo-accent"],
    )


def format_item(spec: FormatSpec) -> FormatItem:
    return FormatItem(
        slug=spec.slug,
        title=spec.title,
        description=spec.description,
        duration_presets_seconds=list(spec.duration_presets_s),
        default_aspects=list(spec.default_aspects),
        fields_kind=spec.fields_kind,
        promotional=spec.promotional,
        hook_window_ms=spec.hook_window_ms,
        single_cta=spec.single_cta,
        numbered_steps=spec.numbered_steps,
        max_media_requests=spec.max_media_requests,
        is_default=spec.slug == DEFAULT_VIDEO_TYPE,
    )


def engine_authoring_guide() -> AuthoringGuide:
    return AuthoringGuide(
        runtime_version=RUNTIME_VERSION,
        guide=guide_text(),
        runtime_contract=runtime_contract(),
        storyboard_schema=dict(storyboard_schema()),
        scene_module_schema=dict(scene_module_schema()),
        runtime_one_two_contract=runtime_one_two_contract(),
        scene_module_v2_schema=dict(scene_module_v2_schema()),
        library_registry=dict(library_registry()),
        component_catalog=dict(component_catalog()),
        library_selection=library_selection_text(),
        resources=[
            CONTRACT_URI,
            CONTRACT_V1_2_URI,
            STORYBOARD_SCHEMA_URI,
            SCENE_MODULE_SCHEMA_URI,
            SCENE_MODULE_V2_SCHEMA_URI,
        ],
    )


class SkillsAdapter:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    async def styles(self, user_id: UUID) -> list[StyleItem]:
        system = await build_skill_catalog(self._resources).styles()
        styles = [
            StyleItem(
                slug=option.slug,
                name=option.name,
                description=option.description,
                owner="system",
                palette=palette_of(option.palette),
            )
            for option in system
        ]
        listing = await user_skills_service_for(self._resources).list_skills(
            user_id, SkillLayer.STYLE, None, SLUG_SCAN_PAGE
        )
        styles.extend(
            StyleItem(slug=item.slug, name=item.name, description=item.description, owner="user", palette=None)
            for item in listing.items
            if item.is_enabled
        )
        return styles

    async def skills(self, user_id: UUID, layer: str | None, cursor: str | None, limit: int) -> SkillList:
        codec = self._resources.cursor_codec
        listing = await user_skills_service_for(self._resources).list_skills(
            user_id, SkillLayer(layer) if layer is not None else None, codec.decode(cursor) if cursor else None, limit
        )
        items = [
            SkillItem(
                slug=item.slug,
                name=item.name,
                description=item.description,
                layer=item.layer,
                owner="user",
                enabled=item.is_enabled,
                resource_uri=skill_uri(item.slug),
            )
            for item in listing.items
        ]
        items.extend(
            SkillItem(
                slug=item.slug,
                name=item.name,
                description=item.description,
                layer=item.layer.value,
                owner="system",
                enabled=True,
                resource_uri=skill_uri(item.slug),
            )
            for item in listing.system
        )
        return SkillList(
            skills=items, next_cursor=codec.encode(listing.next_cursor) if listing.next_cursor is not None else None
        )

    async def skill(self, user_id: UUID, slug: str) -> SkillDocument:
        owned = await self._own_skill(user_id, slug)
        if owned is not None:
            return owned
        async with self._resources.database.transaction() as session:
            summary = await PublicSkillSummaries(session).get(slug)
        if summary is None:
            raise SkillNotFoundError
        return SkillDocument(
            slug=summary.slug,
            name=summary.name,
            description=summary.description,
            layer=summary.layer,
            owner="system",
            version=summary.version,
            content_kind="public_summary" if summary.summary_md is not None else "unavailable",
            content=summary.summary_md,
        )

    async def _own_skill(self, user_id: UUID, slug: str) -> SkillDocument | None:
        service = user_skills_service_for(self._resources)
        cursor = None
        for _ in range(SLUG_SCAN_PAGES):
            listing = await service.list_skills(user_id, None, cursor, SLUG_SCAN_PAGE)
            record = next((item for item in listing.items if item.slug == slug), None)
            if record is not None:
                if record.current_version is None:
                    return SkillDocument(
                        slug=record.slug,
                        name=record.name,
                        description=record.description,
                        layer=record.layer,
                        owner="user",
                        version=None,
                        content_kind="unavailable",
                        content=None,
                    )
                version = await service.version(user_id, record.id, record.current_version)
                return SkillDocument(
                    slug=record.slug,
                    name=record.name,
                    description=record.description,
                    layer=record.layer,
                    owner="user",
                    version=version.version,
                    content_kind="full",
                    content=version.body,
                )
            if listing.next_cursor is None:
                return None
            cursor = listing.next_cursor
        return None

    async def formats(self) -> FormatList:
        specs = await asyncio.to_thread(shipped_format_specs)
        served = await build_skill_catalog(self._resources).by_slugs(list(FORMAT_SLUGS))
        enabled = {summary.slug for summary in served if summary.layer is SkillLayer.FORMAT}
        return FormatList(
            formats=[format_item(specs[slug]) for slug in FORMAT_SLUGS if slug in enabled and slug in specs],
            default_video_type=DEFAULT_VIDEO_TYPE,
        )

    def authoring_guide(self) -> AuthoringGuide:
        return engine_authoring_guide()
