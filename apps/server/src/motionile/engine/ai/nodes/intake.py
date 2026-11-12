from collections.abc import Sequence
from typing import Final

from pydantic import JsonValue

from motionile.engine.ai.graphs.deps import PipelineDependencies
from motionile.engine.ai.graphs.errors import PipelineError, PipelineErrorCode, pipeline_error
from motionile.engine.ai.graphs.events import EventType, emit
from motionile.engine.ai.graphs.issues import static_records
from motionile.engine.ai.graphs.stages import Stage
from motionile.engine.ai.graphs.state import IssueRecord, PipelineState
from motionile.engine.ai.nodes.blocks import module_text
from motionile.engine.ai.nodes.common import call_context, job_id_of, stage_scope
from motionile.engine.ai.nodes.scene_work import enabled_runtime_asset_slugs
from motionile.engine.ai.ports import SceneRecord
from motionile.engine.ai.scenes.literals import scene_literals
from motionile.engine.ai.storyboards import AnyStoryboard

SCANNED_SOURCE: Final = "custom_scene_module"
STATIC_REPORT_KIND: Final = "static"


def submitted_modules(records: Sequence[SceneRecord], storyboard: AnyStoryboard) -> list[SceneRecord]:
    expected = [scene.id for scene in storyboard.scenes]
    if sorted(record.scene_id for record in records) != sorted(expected):
        raise pipeline_error(PipelineErrorCode.COMPOSITION_INVALID)
    if any(record.module is None for record in records):
        raise pipeline_error(PipelineErrorCode.COMPOSITION_INVALID)
    return list(records)


async def scan_modules(deps: PipelineDependencies, records: Sequence[SceneRecord]) -> None:
    scanner = deps.scanner_factory(await deps.prompts.all_active(), ())
    for record in records:
        module = record.module
        if module is not None:
            scanner.ensure_clean_scene(module_text(module), scene_literals(module), source=SCANNED_SOURCE)


async def run_intake(deps: PipelineDependencies, state: PipelineState) -> PipelineState:
    job_id = job_id_of(state)
    async with stage_scope(deps, job_id, Stage.INTAKE):
        job = await deps.store.snapshot(job_id)
        custom = job.options.custom_render
        approved = await deps.store.approved_storyboard(job_id)
        if custom is None or approved is None:
            raise pipeline_error(PipelineErrorCode.STORYBOARD_INVALID)
        verdict = await deps.output_guard.check_storyboard(
            approved.content, call_context(job, Stage.INTAKE, f"intake:output:{approved.version}")
        )
        if not verdict.allowed and verdict.code is not None and verdict.message is not None:
            raise PipelineError(verdict.code.value, verdict.message)
        await scan_modules(deps, submitted_modules(await deps.store.scenes(job_id), approved.content))
        await emit(deps, job_id, EventType.GUARD_PASSED, Stage.INTAKE)
    return {"skills": [approved.content.style_skill], "auto_repair": custom.auto_repair, "attempts": {}}


def static_report(records: Sequence[IssueRecord]) -> dict[str, JsonValue]:
    return {
        "valid": False,
        "errors": len(records),
        "warnings": 0,
        "issues": [
            {
                "code": record["code"],
                "severity": record["severity"],
                "kind": record["kind"],
                "sceneId": record["scene_id"],
                "aspect": record["aspect"],
                "timeMs": record["time_ms"],
                "message": record["message"],
            }
            for record in records
        ],
        "report": {"kind": STATIC_REPORT_KIND},
    }


async def run_custom_scenes(deps: PipelineDependencies, state: PipelineState) -> PipelineState:
    job_id = job_id_of(state)
    async with stage_scope(deps, job_id, Stage.SCENES):
        approved = await deps.store.approved_storyboard(job_id)
        if approved is None:
            raise pipeline_error(PipelineErrorCode.STORYBOARD_INVALID)
        records = submitted_modules(await deps.store.scenes(job_id), approved.content)
        issues = static_records(
            records, budgets=deps.config.budgets, runtime_assets=await enabled_runtime_asset_slugs(deps)
        )
        if issues and not state.get("auto_repair", False):
            await deps.store.save_reports(job_id, validation=static_report(issues), review={})
        return {"issues": issues, "attempts": {record.scene_id: record.attempts for record in records}}


async def run_reject(deps: PipelineDependencies, state: PipelineState) -> PipelineState:
    del deps
    errors = sum(1 for record in state.get("issues", []) if record["severity"] == "error")
    raise pipeline_error(PipelineErrorCode.VALIDATION_FAILED, f"{errors} blocking issue(s)")
