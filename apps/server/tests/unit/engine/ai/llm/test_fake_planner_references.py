from uuid import UUID, uuid4

from tests.fakes.llm import InMemoryUsageLedger
from tests.unit.engine.ai.llm.support import FIXTURES_ROOT, make_call

from motionile.engine.ai.llm.config import StaticBudget
from motionile.engine.ai.llm.fake import FakeLlm
from motionile.engine.ai.llm.fake_planner import references_in
from motionile.engine.ai.llm.metadata import CallMetadataKey
from motionile.engine.ai.llm.models import LlmTask
from motionile.engine.ai.storyboard import Storyboard


def fake_llm() -> FakeLlm:
    return FakeLlm(fixtures_root=FIXTURES_ROOT, ledger=InMemoryUsageLedger(), budget=StaticBudget(1_000_000))


def blocks_with(chunk_ids: list[UUID], memory: str = "", skill: str = "") -> list[str]:
    blocks = [
        f'<reference_document id="{chunk_id}" source="Notes">\ntext\n</reference_document>' for chunk_id in chunk_ids
    ]
    if memory:
        blocks.append(f"<user_memory>\n- preference: {memory}\n</user_memory>")
    if skill:
        blocks.append(f'<user_skill name="Calm">\n{skill}\n</user_skill>')
    blocks.append("<user_query>\nmarker-fromquery should be ignored\n</user_query>")
    return blocks


def test_the_references_are_read_from_the_blocks_only() -> None:
    first, second = uuid4(), uuid4()

    found = references_in(blocks_with([first, second, first], memory="Likes marker-Alpha", skill="Use marker-beta"))

    assert found.chunk_ids == (first, second)
    assert found.has_memory is True
    assert found.memory_markers == ("marker-alpha",)
    assert found.skill_markers == ("marker-beta",)


def test_no_reference_blocks_means_no_references() -> None:
    found = references_in(["<user_query>\nHow do tides work?\n</user_query>"])

    assert found.chunk_ids == ()
    assert found.has_memory is False
    assert found.memory_markers == ()
    assert found.skill_markers == ()


async def test_the_fake_planner_cites_the_shown_chunks_and_echoes_the_markers() -> None:
    chunks = [uuid4(), uuid4(), uuid4()]
    call = make_call(LlmTask.PLAN)
    call = type(call)(
        task=call.task,
        context=call.context,
        system_blocks=call.system_blocks,
        user_blocks=blocks_with(chunks, memory="Teaches nurses marker-mem", skill="Pace calmly marker-skill"),
        metadata={**call.metadata, CallMetadataKey.DURATION_MS.value: "30000"},
    )

    result = await fake_llm().generate(call, Storyboard)

    board = result.output
    assert board.version == 2
    assert set(board.cited_chunk_ids) == set(chunks)
    assert all(1 <= len(scene.citations) <= 2 for scene in board.scenes)
    assert all(set(scene.citations) <= set(chunks) for scene in board.scenes)
    assert "marker-mem" in board.summary
    assert len(board.summary) <= 600
    assert all("marker-skill" in scene.visual_brief for scene in board.scenes)


async def test_the_fake_planner_without_references_stays_a_version_one_document() -> None:
    result = await fake_llm().generate(make_call(LlmTask.PLAN), Storyboard)

    assert result.output.version == 1
    assert result.output.cited_chunk_ids == []
