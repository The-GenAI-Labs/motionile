import json

from mcp_types import TextResourceContents
from tests.fakes.mcp import principal
from tests.unit.mcp_server.support import connected, new_world

from motionile.engine.render.runtime.components import load_component_catalog
from motionile.mcp.resource_catalog import CONTRACT_V1_2_URI, SCENE_MODULE_V2_SCHEMA_URI
from motionile.mcp.scopes import SCOPES, SKILLS_READ

GUIDE_PARTS = (
    "guide",
    "runtimeContract",
    "storyboardSchema",
    "sceneModuleSchema",
    "runtimeOneTwoContract",
    "sceneModuleV2Schema",
    "libraryRegistry",
    "componentCatalog",
    "librarySelection",
)


async def test_the_runtime_one_two_contract_and_schema_are_public_resources() -> None:
    async with connected(new_world(), principal(SKILLS_READ)) as client:
        listed = {str(resource.uri) for resource in (await client.list_resources()).resources}
        contract = await client.read_resource(CONTRACT_V1_2_URI)
        schema = await client.read_resource(SCENE_MODULE_V2_SCHEMA_URI)

    assert {CONTRACT_V1_2_URI, SCENE_MODULE_V2_SCHEMA_URI} <= listed
    assert contract.cache_scope == "public"
    assert isinstance(contract.contents[0], TextResourceContents)
    assert contract.contents[0].text.startswith("# Motionile runtime@1.2 for external authors")
    assert isinstance(schema.contents[0], TextResourceContents)
    document = json.loads(schema.contents[0].text)
    assert document["$id"] == "motionile://schemas/scene-module@2"
    assert {"libraries", "components"} <= set(document["properties"])


async def test_the_authoring_guide_returns_one_runtime_one_two_part_on_request() -> None:
    async with connected(new_world(), principal(*SCOPES)) as client:
        whole = await client.call_tool("get_authoring_guide", {})
        catalog = await client.call_tool("get_authoring_guide", {"section": "component_catalog"})

    assert whole.structured_content is not None
    assert all(whole.structured_content[part] is not None for part in GUIDE_PARTS)
    assert CONTRACT_V1_2_URI in whole.structured_content["resources"]
    assert catalog.structured_content is not None
    kept = {part for part in GUIDE_PARTS if catalog.structured_content[part] is not None}
    assert kept == {"componentCatalog"}
    names = [entry["name"] for entry in catalog.structured_content["componentCatalog"]["components"]]
    assert names == list(load_component_catalog().names())


async def test_validate_scenes_accepts_scene_module_v2_input() -> None:
    async with connected(new_world(), principal(*SCOPES)) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}

    schema = json.dumps(tools["validate_scenes"].input_schema)
    assert "libraries" in schema
    assert "components" in schema
    assert "scene-module@2" in schema
