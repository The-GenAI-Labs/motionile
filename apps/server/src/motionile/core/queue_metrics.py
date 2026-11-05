from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any, LiteralString

from motionile.core.metrics import emit_queue_depth
from motionile.core.tasks.app import registered_task_app
from motionile.core.tasks.registry import Queue, periodic_task

PUBLISH_QUEUE_DEPTHS_TASK = "ops.publish_queue_depths"
MEASURED_STATUSES = ("todo", "doing")
QUEUE_DEPTH_QUERY: LiteralString = """
SELECT queue_name, status::text AS status, count(*) AS jobs
FROM procrastinate_jobs
WHERE status IN ('todo', 'doing')
  AND (status = 'doing' OR scheduled_at IS NULL OR scheduled_at <= now())
GROUP BY queue_name, status
"""

type QueryAll = Callable[[LiteralString], Awaitable[list[dict[str, Any]]]]


def queue_depths(rows: Sequence[Mapping[str, Any]]) -> dict[tuple[str, str], int]:
    depths = {(queue.value, status): 0 for queue in Queue for status in MEASURED_STATUSES}
    for row in rows:
        key = (str(row["queue_name"]), str(row["status"]))
        if key in depths:
            depths[key] = int(row["jobs"])
    return depths


async def publish_queue_depths(query_all: QueryAll) -> dict[tuple[str, str], int]:
    depths = queue_depths(await query_all(QUEUE_DEPTH_QUERY))
    for (queue, status), count in depths.items():
        emit_queue_depth(queue, status, count)
    return depths


async def query_task_database(query: LiteralString) -> list[dict[str, Any]]:
    return await registered_task_app().connector.execute_query_all_async(query)


@periodic_task(name=PUBLISH_QUEUE_DEPTHS_TASK, queue=Queue.DEFAULT, cron="* * * * *", retry=False)
async def publish_queue_depths_task() -> None:
    await publish_queue_depths(query_task_database)
