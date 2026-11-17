from functools import cache

from motionile.mcp.registry import ToolRegistry
from motionile.mcp.tools.account import account_tools
from motionile.mcp.tools.brand import brand_tools
from motionile.mcp.tools.catalog import catalog_tools
from motionile.mcp.tools.creation import creation_tools
from motionile.mcp.tools.knowledge import knowledge_tools
from motionile.mcp.tools.memory import memory_tools
from motionile.mcp.tools.publishing import publishing_tools
from motionile.mcp.tools.skills import skills_tools
from motionile.mcp.tools.studio import studio_tools
from motionile.mcp.tools.videos import videos_tools


def core_registry() -> ToolRegistry:
    return ToolRegistry(
        [
            *catalog_tools(),
            *skills_tools(),
            *brand_tools(),
            *account_tools(),
            *creation_tools(),
            *videos_tools(),
            *knowledge_tools(),
            *memory_tools(),
            *publishing_tools(),
            *studio_tools(),
        ]
    )


@cache
def tool_registry() -> ToolRegistry:
    return core_registry()


__all__ = ["core_registry", "tool_registry"]
