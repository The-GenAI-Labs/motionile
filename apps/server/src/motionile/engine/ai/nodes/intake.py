from collections.abc import Mapping, Sequence
from typing import Final
from uuid import UUID

from pydantic import JsonValue

from motionile.engine.ai.graphs.deps import PipelineDependencies
from motionile.engine.ai.graphs.errors import PipelineError, PipelineErrorCode, pipeline_error
from motionile.engine.ai.graphs.events import EventType, FallbackReason, emit
from motionile.engine.ai.graphs.issues import static_records
from motionile.engine.ai.graphs.stages import Stage
from motionile.engine.ai.graphs.state import IssueRecord, PipelineState
from motionile.engine.ai.nodes.blocks import module_text
from motionile.engine.ai.nodes.common import call_context, job_id_of, stage_scope
from motionile.engine.ai.nodes.custom_context import cited_passages
from motionile.engine.ai.nodes.scene_work import enabled_runtime_asset_slugs
from motionile.engine.ai.ports import SceneAttemptKind, SceneRecord
from motionile.engine.ai.references.ports import RetrievedPassages
from motionile.engine.ai.scenes.fallback import fallback_module
from motionile.engine.ai.scenes.literals import scene_literals
from motionile.engine.ai.scenes.sources_card import CardSource, sources_card_module
from motionile.engine.ai.storyboards import AnyStoryboard

SCANNED_SOURCE: Final = "custom_scene_module"
STATIC_REPORT_KIND: Final = "static"


def card_scene_ids(storyboard: AnyStoryboard) -> frozenset[str]:
    return frozenset(scene.id for scene in storyboard.scenes if scene.is_sources_card)


def submitted_modules(records: Sequence[SceneRecord], storyboard: AnyStoryboard) -> list[SceneRecord]:
    cards = card_scene_ids(storyboard)
    submitted = [record for record in records if record.scene_id not in cards]
    expected = [scene.id for scene in storyboard.scenes if scene.id not in cards]
    if sorted(record.scene_id for record in submitted) != sorted(expected):
        raise pipeline_error(PipelineErrorCode.COMPOSITION_INVALID)
    if any(record.module is None for record in submitted):
        raise pipeline_error(PipelineErrorCode.COMPOSITION_INVALID)
    return submitted


def card_sources(passages: RetrievedPassages, pages: Sequence[Mapping[str, str | None]]) -> list[CardSource]:
    seen: set[tuple[str, str | None]] = set()
    sources: list[CardSource] = []
    for title, uri in [
        *((passage.source_title, passage.source_uri) for passage in passages.items),
        *((page.get("title") or "", page.get("uri")) for page in pages),
    ]:
        if title and (title, uri) not in seen:
            seen.add((title, uri))
            sources.append(CardSource(title, uri))
    return sources


async def build_custom_card(
    deps: PipelineDependencies, state: PipelineState, job_id: UUID, storyboard: AnyStoryboard
) -> None:
    cards = card_scene_ids(storyboard)
    stored = {record.scene_id for record in await deps.store.scenes(job_id) if record.module is not None}
    if not cards or cards <= stored:
        return
    job = await deps.store.snapshot(job_id)
    passages = await cited_passages(deps, job, storyboard)
    sources = card_sources(passages, state.get("web_pages", []))
    for scene_id in cards - stored:
        if sources:
            module = sources_card_module(storyboard.language, sources)
            await deps.store.save_scene_module(job_id, module, SceneAttemptKind.INITIAL, [])
            await emit(deps, job_id, EventType.SCENE_GENERATED, Stage.SCENES, {"sceneId": scene_id})
        else:
            await deps.store.save_scene_module(job_id, fallback_module(scene_id), SceneAttemptKind.FALLBACK, [])
            await emit(
                deps,
                job_id,
                EventType.SCENE_FALLBACK,
                Stage.SCENES,
                {"sceneId": scene_id, "reason": FallbackReason.SOURCES_UNAVAILABLE.value},
            )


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
        await build_custom_card(deps, state, job_id, approved.content)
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
