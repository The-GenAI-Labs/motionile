from typing import Any

from tests.fakes.llm import InMemoryUsageLedger
from tests.fakes.studio import StudioHarness, build_studio_harness
from tests.unit.engine.ai.llm.support import FIXTURES_ROOT
from tests.unit.engine.ai.support import StaticPrompts
from tests.unit.modules.studio.support import USER, add_clip_request, new_project, ready_asset, revision

from motionile.core.ids import new_id
from motionile.engine.ai.guardrails import InputGuard
from motionile.engine.ai.llm.config import StaticBudget, StaticRouting
from motionile.engine.ai.llm.fake import FakeLlm
from motionile.engine.ai.llm.routing import DEFAULT_ROUTING
from motionile.engine.ai.studio import AgentTurnRequest, AgentTurnResult, StudioAgent
from motionile.engine.studio import AssetCatalog
from motionile.modules.studio.agent_service import StudioAgentService
from motionile.modules.studio.domain import AGENT_TURN_REFERENCE
from motionile.modules.studio.schemas import AgentTurnCreateRequest


class FakeRunner:
    def __init__(self) -> None:
        self.requests: list[AgentTurnRequest] = []

    async def run(self, request: AgentTurnRequest, assets: AssetCatalog) -> AgentTurnResult:
        self.requests.append(request)
        llm = FakeLlm(fixtures_root=FIXTURES_ROOT, ledger=InMemoryUsageLedger(), budget=StaticBudget(1_000_000))
        prompts = StaticPrompts()
        agent = StudioAgent(
            llm, prompts, InputGuard(llm, prompts), StaticRouting(DEFAULT_ROUTING), assets, lambda: str(new_id())
        )
        return await agent.run(request)


class Events:
    def __init__(self) -> None:
        self.items: list[tuple[str, dict[str, Any]]] = []

    async def __call__(self, event: str, payload: dict[str, Any]) -> None:
        self.items.append((event, payload))

    def names(self) -> list[str]:
        return [name for name, _ in self.items]


def service_for(harness: StudioHarness) -> tuple[StudioAgentService, FakeRunner]:
    runner = FakeRunner()
    return StudioAgentService(harness.service, runner, harness.screen), runner


async def test_a_successful_turn_saves_an_agent_revision_and_commits_the_turn_credits() -> None:
    harness = build_studio_harness()
    project = await new_project(harness)
    service, _ = service_for(harness)
    events = Events()

    await service.run_turn(USER, project.id, AgentTurnCreateRequest(message="make it 9:16", base_version=1), events)

    assert events.names() == ["turn.started", "turn.completed"]
    completed = events.items[1][1]
    assert completed["creditsCharged"] == 2
    assert completed["result"]["revision"]["author"] == "agent"
    assert completed["result"]["project"]["aspect"] == "9:16"
    reservation = next(iter(harness.credits.reservations.values()))
    assert reservation.ref_type == AGENT_TURN_REFERENCE
    assert reservation.status == "committed"
    assert harness.screen.seen == ["Launch film", "make it 9:16"]


async def test_a_turn_without_edits_still_costs_the_turn_and_saves_nothing() -> None:
    harness = build_studio_harness()
    project = await new_project(harness)
    service, _ = service_for(harness)
    events = Events()

    await service.run_turn(USER, project.id, AgentTurnCreateRequest(message="hello there", base_version=1), events)

    assert events.items[1][1]["result"] is None
    assert len(harness.world.revisions) == 1


async def test_a_failed_turn_releases_its_credits_and_reports_the_code() -> None:
    harness = build_studio_harness()
    project = await new_project(harness)
    service, _ = service_for(harness)
    events = Events()

    await service.run_turn(
        USER, project.id, AgentTurnCreateRequest(message="mo-fake-studio:invalid", base_version=1), events
    )

    assert events.names() == ["turn.started", "turn.failed"]
    assert events.items[1][1]["code"] == "studio_clip_not_found"
    assert next(iter(harness.credits.reservations.values())).status == "released"
    assert len(harness.world.revisions) == 1


async def test_a_stale_version_fails_before_anything_is_reserved() -> None:
    harness = build_studio_harness()
    project = await new_project(harness)
    await harness.service.apply_revision(USER, project.id, revision(1, {"op": "set_project", "name": "Moved on"}))
    service, runner = service_for(harness)
    events = Events()

    await service.run_turn(USER, project.id, AgentTurnCreateRequest(message="make it 9:16", base_version=1), events)

    assert events.names() == ["turn.failed"]
    assert events.items[0][1]["code"] == "studio_version_conflict"
    assert harness.credits.reservations == {}
    assert runner.requests == []


async def test_a_blocked_message_is_refused_and_released() -> None:
    harness = build_studio_harness()
    project = await new_project(harness)
    harness.screen.blocked.add("something harmful")
    service, runner = service_for(harness)
    events = Events()

    await service.run_turn(
        USER, project.id, AgentTurnCreateRequest(message="something harmful", base_version=1), events
    )

    assert events.items[-1][1]["code"] == "content_blocked"
    assert next(iter(harness.credits.reservations.values())).status == "released"
    assert runner.requests == []


async def test_the_agent_sees_ready_media_and_their_transcripts() -> None:
    harness = build_studio_harness()
    project = await new_project(harness)
    asset = await ready_asset(harness, project.id, words=[[0, 400, "Hi"]])
    added = await harness.service.apply_revision(USER, project.id, add_clip_request(project, asset.id))
    service, runner = service_for(harness)
    events = Events()

    await service.run_turn(
        USER,
        project.id,
        AgentTurnCreateRequest(message="add captions", base_version=added.project.version),
        events,
    )

    sent = runner.requests[0]
    assert [item.id for item in sent.assets] == [str(asset.id)]
    assert str(asset.id) in sent.transcripts
    assert events.names()[-1] == "turn.completed"
