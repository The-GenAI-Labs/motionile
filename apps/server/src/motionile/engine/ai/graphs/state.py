from typing import Literal, TypedDict

from pydantic import JsonValue


class IssueRecord(TypedDict):
    scene_id: str
    code: str
    severity: Literal["error", "warning"]
    kind: str
    message: str
    aspect: str | None
    time_ms: int | None
    detail: dict[str, JsonValue]


class PipelineState(TypedDict, total=False):
    job_id: str
    skills: list[str]
    user_skills: dict[str, str]
    pinned_skills: list[str]
    style_tokens: dict[str, str]
    context_text: str
    memory_ids: list[str]
    chunk_ids: list[str]
    base_version: int
    planned_version: int
    approval_version: int
    approval_requested: bool
    decision: Literal["approve", "regenerate"]
    instructions: str | None
    attempts: dict[str, int]
    issues: list[IssueRecord]
    reviewed: list[str]
    auto_repair: bool
    brand: dict[str, JsonValue] | None
    web_pages: list[dict[str, str | None]]
