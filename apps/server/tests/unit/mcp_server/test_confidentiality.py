import json

from tests.fakes.mcp import principal
from tests.unit.engine.ai.support import active_prompt_from
from tests.unit.mcp_server.support import connected, new_world
from tests.unit.mcp_server.test_tools import READ_CALLS

from motionile.engine.ai.prompts import load_prompt_sources
from motionile.engine.ai.prompts.canary import CANARY_PREFIX, OutputScanner, shingles_of, words_of
from motionile.engine.ai.prompts.loader import load_runtime_reference, runtime_reference_parts
from motionile.engine.ai.skills import load_library, shipped_system_skills
from motionile.mcp.prompts import PROMPTS
from motionile.mcp.resource_catalog import (
    CONTRACT_URI,
    CONTRACT_V1_2_URI,
    SCENE_MODULE_SCHEMA_URI,
    SCENE_MODULE_V2_SCHEMA_URI,
    STORYBOARD_SCHEMA_URI,
    STYLES_URI,
)
from motionile.mcp.scopes import SCOPES
from motionile.mcp.server import INSTRUCTIONS
from motionile.mcp.ui.resources import UI_RESOURCES

SHARED_WORDS = 12


async def published_texts() -> list[str]:
    texts = [INSTRUCTIONS]
    async with connected(new_world(), principal(*SCOPES)) as client:
        texts.extend(json.dumps(tool.model_dump(by_alias=True)) for tool in (await client.list_tools()).tools)
        for prompt in PROMPTS:
            arguments = {argument.name: "redis caching" for argument in prompt.arguments}
            texts.append((await client.get_prompt(prompt.name, arguments)).model_dump_json())
        for uri in (
            CONTRACT_URI,
            CONTRACT_V1_2_URI,
            STORYBOARD_SCHEMA_URI,
            SCENE_MODULE_SCHEMA_URI,
            SCENE_MODULE_V2_SCHEMA_URI,
            STYLES_URI,
            "motionile://skills/minimal-dark",
        ):
            texts.append((await client.read_resource(uri)).model_dump_json())
        texts.extend([(await client.read_resource(item.uri)).model_dump_json() for item in UI_RESOURCES])
        for name, arguments in READ_CALLS:
            texts.append((await client.call_tool(name, arguments)).model_dump_json())
    return texts


def shared_runs(text: str, protected: str) -> set[tuple[str, ...]]:
    protected_shingles = set(shingles_of(words_of(protected), SHARED_WORDS))
    return {shingle for shingle in shingles_of(words_of(text), SHARED_WORDS) if shingle in protected_shingles}


async def test_nothing_mcp_publishes_contains_a_prompt_canary() -> None:
    prompts = [active_prompt_from(source) for source in load_prompt_sources()]
    scanner = OutputScanner(prompts, ())

    for text in await published_texts():
        assert CANARY_PREFIX not in text
        assert not scanner.contains_canary(text)
        assert all(prompt.canary not in text for prompt in prompts)


async def test_nothing_mcp_publishes_repeats_a_system_prompt_or_skill() -> None:
    sources = load_prompt_sources()
    skills = load_library()
    texts = await published_texts()

    assert skills
    for text in texts:
        for source in sources:
            assert shared_runs(text, source.body) == set(), source.key
        for skill in skills:
            assert shared_runs(text, skill.body) == set(), skill.slug
        for system_skill in shipped_system_skills():
            assert shared_runs(text, system_skill.body) == set(), system_skill.slug
        for reference in (load_runtime_reference(), runtime_reference_parts()[1]):
            assert shared_runs(text, reference) == set()
