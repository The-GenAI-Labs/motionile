from collections.abc import Iterable, Mapping
from typing import Final

CATALOG_READ: Final = "catalog:read"
SKILLS_READ: Final = "skills:read"
VIDEOS_READ: Final = "videos:read"
VIDEOS_CREATE: Final = "videos:create"
VIDEOS_MANAGE: Final = "videos:manage"
CREDITS_READ: Final = "credits:read"
KNOWLEDGE_READ: Final = "knowledge:read"
KNOWLEDGE_WRITE: Final = "knowledge:write"
MEMORY_READ: Final = "memory:read"
MEMORY_WRITE: Final = "memory:write"
PUBLISHING_READ: Final = "publishing:read"
PUBLISHING_WRITE: Final = "publishing:write"
STUDIO_READ: Final = "studio:read"
STUDIO_WRITE: Final = "studio:write"

SCOPES: Final = (
    CATALOG_READ,
    SKILLS_READ,
    VIDEOS_READ,
    VIDEOS_CREATE,
    VIDEOS_MANAGE,
    CREDITS_READ,
    KNOWLEDGE_READ,
    KNOWLEDGE_WRITE,
    MEMORY_READ,
    MEMORY_WRITE,
    PUBLISHING_READ,
    PUBLISHING_WRITE,
    STUDIO_READ,
    STUDIO_WRITE,
)
DEFAULT_SCOPES: Final = (CATALOG_READ, SKILLS_READ, VIDEOS_READ, CREDITS_READ)

TOOL_SCOPES: Final[Mapping[str, tuple[str, ...]]] = {
    "list_categories": (CATALOG_READ,),
    "search_topics": (CATALOG_READ,),
    "get_topic": (CATALOG_READ,),
    "list_styles": (SKILLS_READ,),
    "list_formats": (SKILLS_READ,),
    "list_brand_profiles": (SKILLS_READ,),
    "list_skills": (SKILLS_READ,),
    "get_skill": (SKILLS_READ,),
    "get_authoring_guide": (SKILLS_READ,),
    "list_voices": (VIDEOS_READ,),
    "get_credits": (CREDITS_READ,),
    "estimate": (CREDITS_READ,),
    "create_video": (VIDEOS_CREATE,),
    "get_storyboard": (VIDEOS_READ,),
    "update_storyboard": (VIDEOS_MANAGE,),
    "regenerate_storyboard": (VIDEOS_MANAGE,),
    "approve_storyboard": (VIDEOS_MANAGE,),
    "validate_storyboard": (VIDEOS_CREATE,),
    "validate_scenes": (VIDEOS_CREATE,),
    "render_custom_video": (VIDEOS_CREATE,),
    "list_videos": (VIDEOS_READ,),
    "get_video": (VIDEOS_READ,),
    "cancel_video": (VIDEOS_MANAGE,),
    "revise_video": (VIDEOS_CREATE,),
    "delete_video": (VIDEOS_MANAGE,),
    "create_share_link": (VIDEOS_MANAGE,),
    "revoke_share_link": (VIDEOS_MANAGE,),
    "list_sources": (KNOWLEDGE_READ,),
    "get_source": (KNOWLEDGE_READ,),
    "add_source_url": (KNOWLEDGE_WRITE,),
    "list_memories": (MEMORY_READ,),
    "add_memory": (MEMORY_WRITE,),
    "list_connected_accounts": (PUBLISHING_READ,),
    "draft_publication": (PUBLISHING_WRITE,),
    "publish": (PUBLISHING_WRITE,),
    "get_publication": (PUBLISHING_READ,),
    "list_studio_projects": (STUDIO_READ,),
    "get_studio_project": (STUDIO_READ,),
    "edit_studio_project": (STUDIO_WRITE,),
    "export_studio_project": (STUDIO_WRITE,),
}

RESOURCE_SCOPES: Final[Mapping[str, tuple[str, ...]]] = {
    "contract": (SKILLS_READ,),
    "schemas": (SKILLS_READ,),
    "skills": (SKILLS_READ,),
    "styles": (SKILLS_READ,),
    "topics": (CATALOG_READ,),
    "videos": (VIDEOS_READ,),
    "publications": (PUBLISHING_READ,),
}


def ordered(scopes: Iterable[str]) -> tuple[str, ...]:
    wanted = set(scopes)
    return tuple(scope for scope in SCOPES if scope in wanted)


def missing_scopes(granted: frozenset[str], required: Iterable[str]) -> tuple[str, ...]:
    return ordered(scope for scope in required if scope not in granted)


def scopes_for_tool(name: str) -> tuple[str, ...] | None:
    return TOOL_SCOPES.get(name)
