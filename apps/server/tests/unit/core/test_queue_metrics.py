from typing import Any, LiteralString

from motionile.core.queue_metrics import QUEUE_DEPTH_QUERY, publish_queue_depths, queue_depths


def test_every_queue_and_status_is_reported_even_when_empty() -> None:
    depths = queue_depths([{"queue_name": "render", "status": "todo", "jobs": 4}])

    assert depths[("render", "todo")] == 4
    assert depths[("generation", "doing")] == 0
    assert set(depths) == {
        (queue, status)
        for queue in ("default", "billing", "publishing", "generation", "render")
        for status in ("todo", "doing")
    }


def test_unknown_queues_are_ignored() -> None:
    depths = queue_depths([{"queue_name": "elsewhere", "status": "todo", "jobs": 9}])

    assert ("elsewhere", "todo") not in depths


async def test_publishing_reads_only_waiting_and_running_jobs() -> None:
    queries: list[str] = []

    async def query_all(query: LiteralString) -> list[dict[str, Any]]:
        queries.append(query)
        return [{"queue_name": "billing", "status": "doing", "jobs": 2}]

    depths = await publish_queue_depths(query_all)

    assert queries == [QUEUE_DEPTH_QUERY]
    assert "status IN ('todo', 'doing')" in QUEUE_DEPTH_QUERY
    assert "scheduled_at <= now()" in QUEUE_DEPTH_QUERY
    assert depths[("billing", "doing")] == 2
