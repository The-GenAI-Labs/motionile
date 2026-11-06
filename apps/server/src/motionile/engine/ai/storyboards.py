import json
from collections.abc import Mapping
from typing import Final, cast

from motionile.engine.ai.claims import duration_numbers
from motionile.engine.ai.formats.claims_check import validate_claims, validate_quotes
from motionile.engine.ai.formats.fields import derived_numbers
from motionile.engine.ai.formats.spec import FormatSpec
from motionile.engine.ai.formats.structure import content_scenes, structure_issues
from motionile.engine.ai.storyboard import (
    CITED_STORYBOARD_VERSION,
    STORYBOARD_VERSION,
    MediaLimits,
    Storyboard,
    StoryboardDocument,
    StoryboardExpectation,
    StoryboardIssue,
    StoryboardIssueCode,
    StoryboardLimits,
    validate_storyboard,
)
from motionile.engine.ai.storyboard_v3 import STORYBOARD_V3_VERSION, StoryboardV3

type AnyStoryboard = Storyboard | StoryboardV3

STORYBOARD_VERSIONS: Final = (STORYBOARD_VERSION, CITED_STORYBOARD_VERSION, STORYBOARD_V3_VERSION)
VERSION_KEY: Final = "version"


def read_storyboard(data: object) -> AnyStoryboard:
    if isinstance(data, Storyboard | StoryboardV3):
        return data
    if isinstance(data, Mapping) and cast("Mapping[str, object]", data).get(VERSION_KEY) == STORYBOARD_V3_VERSION:
        return StoryboardV3.model_validate(data)
    return Storyboard.model_validate(data)


def read_storyboard_json(text: str | bytes) -> AnyStoryboard:
    return read_storyboard(json.loads(text))


def is_v3(storyboard: StoryboardDocument) -> bool:
    return storyboard.version == STORYBOARD_V3_VERSION


def video_type_issues(storyboard: StoryboardV3, expectation: StoryboardExpectation) -> list[StoryboardIssue]:
    expected = expectation.video_type
    if expected is None or storyboard.video_type == expected:
        return []
    return [
        StoryboardIssue(
            code=StoryboardIssueCode.VIDEO_TYPE_MISMATCH,
            message=f"The storyboard video type is {storyboard.video_type}; the job asks for {expected}",
        )
    ]


def media_cap(spec: FormatSpec | None, limits: MediaLimits | None) -> int | None:
    if limits is not None:
        return limits.cap_for(spec)
    return spec.max_media_requests if spec is not None else None


def media_issues(storyboard: StoryboardV3, expectation: StoryboardExpectation) -> list[StoryboardIssue]:
    cap = media_cap(expectation.format_spec, expectation.media_limits)
    count = storyboard.media_request_count
    if cap is None or count <= cap:
        return []
    return [
        StoryboardIssue(
            code=StoryboardIssueCode.MEDIA_REQUESTS_LIMIT,
            message=f"The storyboard asks for {count} media items; this video allows {cap}",
            detail={"requests": count, "allowed": cap},
        )
    ]


def step_numbers(storyboard: StoryboardV3, spec: FormatSpec | None) -> set[str]:
    if spec is None or not spec.numbered_steps:
        return set()
    return {str(number) for number in range(1, len(content_scenes(storyboard)) + 1)}


def honesty_issues(storyboard: StoryboardV3, expectation: StoryboardExpectation) -> list[StoryboardIssue]:
    inputs = expectation.claim_inputs
    if inputs is None:
        return []
    spec = expectation.format_spec
    enforced = spec is not None and spec.claims_enforced
    extra = {
        *duration_numbers(storyboard.target_duration_ms // 1000),
        *step_numbers(storyboard, spec),
        *derived_numbers(expectation.format_fields),
    }
    issues = validate_claims(storyboard, inputs, enforce_coverage=enforced, extra_numbers=extra)
    quotes_only = spec is not None and spec.fields_kind == "quotes"
    if enforced or inputs.quotes:
        issues.extend(validate_quotes(storyboard, inputs, quotes_only=quotes_only))
    return issues


def version_issues(storyboard: StoryboardDocument, spec: FormatSpec | None) -> list[StoryboardIssue]:
    if spec is None or not spec.claims_enforced or is_v3(storyboard):
        return []
    return [
        StoryboardIssue(
            code=StoryboardIssueCode.STORYBOARD_VERSION,
            message=(
                f"The {spec.slug} video type needs a storyboard@3 with a claim list; "
                f"this storyboard is version {storyboard.version}"
            ),
        )
    ]


def format_issues(
    storyboard: AnyStoryboard, expectation: StoryboardExpectation, limits: StoryboardLimits
) -> list[StoryboardIssue]:
    spec = expectation.format_spec
    issues = version_issues(storyboard, spec)
    if isinstance(storyboard, StoryboardV3):
        issues.extend(video_type_issues(storyboard, expectation))
        issues.extend(media_issues(storyboard, expectation))
        issues.extend(honesty_issues(storyboard, expectation))
    if spec is not None:
        issues.extend(structure_issues(storyboard, spec, fields=expectation.format_fields, limits=limits))
    return issues


def validate_any_storyboard(
    storyboard: AnyStoryboard, expectation: StoryboardExpectation, limits: StoryboardLimits
) -> list[StoryboardIssue]:
    return [*validate_storyboard(storyboard, expectation, limits), *format_issues(storyboard, expectation, limits)]
