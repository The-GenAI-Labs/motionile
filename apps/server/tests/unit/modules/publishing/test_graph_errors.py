from datetime import UTC, datetime, timedelta

import httpx
import orjson
import pytest
from pydantic import BaseModel, ConfigDict
from tests.fakes.graph_http import GraphScript, build

from motionile.core.http.safe_client import SafeResponse
from motionile.modules.publishing.providers import (
    ClassifiedError,
    ErrorClass,
    ProviderCallError,
    Stage,
    UploadHandle,
)
from motionile.modules.publishing.providers.graph import (
    GraphProvider,
    caption_matches,
    compose_text,
    graph_failure,
    in_window,
    lookup_error,
    needs_new_container,
    normalize_hashtag,
    parse_graph_time,
    read_model,
    regain_wait,
)
from motionile.modules.publishing.providers.instagram import InstagramProvider
from motionile.modules.publishing.providers.threads import ThreadsProvider

URL = "https://graph.facebook.com/v26.0/x"


def response(status: int, body: object, headers: dict[str, str] | None = None) -> SafeResponse:
    return SafeResponse(status, httpx.Headers(headers or {}), orjson.dumps(body), URL)


def classify(
    provider: GraphProvider, status: int, error: dict[str, object], headers: dict[str, str] | None = None
) -> ClassifiedError:
    failure = graph_failure(response(status, {"error": error}, headers))
    return provider.classify_error(failure, Stage.PUBLISH)


@pytest.fixture
def provider() -> GraphProvider:
    built, _ = build(InstagramProvider, GraphScript())
    return built


@pytest.mark.parametrize(
    ("code", "subcode", "error_class", "name"),
    [
        (190, None, ErrorClass.AUTH, "token_invalid"),
        (190, 458, ErrorClass.AUTH, "app_not_installed"),
        (190, 459, ErrorClass.AUTH, "account_checkpointed"),
        (190, 460, ErrorClass.AUTH, "password_changed"),
        (190, 463, ErrorClass.AUTH, "token_expired"),
        (190, 464, ErrorClass.AUTH, "account_unconfirmed"),
        (190, 467, ErrorClass.AUTH, "token_revoked"),
        (190, 492, ErrorClass.AUTH, "page_role_lost"),
        (102, None, ErrorClass.AUTH, "session_invalid"),
        (10, None, ErrorClass.AUTH, "permission_missing"),
        (200, None, ErrorClass.AUTH, "permission_missing"),
        (299, None, ErrorClass.AUTH, "permission_missing"),
        (3, None, ErrorClass.AUTH, "permission_missing"),
        (4, None, ErrorClass.RATE_LIMITED, "app_rate_limited"),
        (17, None, ErrorClass.RATE_LIMITED, "user_rate_limited"),
        (32, None, ErrorClass.RATE_LIMITED, "page_rate_limited"),
        (341, None, ErrorClass.RATE_LIMITED, "app_limit_reached"),
        (613, None, ErrorClass.RATE_LIMITED, "call_rate_limited"),
        (80001, None, ErrorClass.RATE_LIMITED, "page_usage_limited"),
        (80002, None, ErrorClass.RATE_LIMITED, "instagram_usage_limited"),
        (9, 2207042, ErrorClass.RATE_LIMITED, "daily_publish_limit"),
        (25, 2207050, ErrorClass.REJECTED, "account_restricted"),
        (4, 2207051, ErrorClass.REJECTED, "flagged_as_spam"),
        (368, None, ErrorClass.REJECTED, "policy_blocked"),
        (36000, 2207004, ErrorClass.VALIDATION, "image_too_large"),
        (352, 2207026, ErrorClass.VALIDATION, "unsupported_video_format"),
        (36004, 2207010, ErrorClass.VALIDATION, "caption_too_long"),
        (100, 2207040, ErrorClass.VALIDATION, "too_many_mentions"),
        (1, 2207057, ErrorClass.VALIDATION, "thumb_offset_out_of_bounds"),
        (100, 2207023, ErrorClass.VALIDATION, "media_type_unknown"),
        (36003, 2207009, ErrorClass.VALIDATION, "aspect_ratio_invalid"),
        (100, None, ErrorClass.VALIDATION, "invalid_parameter"),
        (506, None, ErrorClass.VALIDATION, "duplicate_post"),
        (100, 1363128, ErrorClass.VALIDATION, "duration_out_of_range"),
        (9007, 2207027, ErrorClass.TRANSIENT, "media_not_ready"),
        (9004, 2207052, ErrorClass.TRANSIENT, "media_fetch_failed"),
        (-2, 2207003, ErrorClass.TRANSIENT, "media_fetch_timeout"),
        (-2, 2207020, ErrorClass.TRANSIENT, "container_expired"),
        (-1, 2207053, ErrorClass.TRANSIENT, "container_error"),
        (-1, 2207001, ErrorClass.TRANSIENT, "platform_unknown_error"),
        (-1, 2207032, ErrorClass.TRANSIENT, "container_creation_failed"),
        (24, 2207008, ErrorClass.TRANSIENT, "container_missing"),
        (24, 2207006, ErrorClass.TRANSIENT, "media_not_found"),
        (1, None, ErrorClass.TRANSIENT, "platform_unknown_error"),
        (2, None, ErrorClass.TRANSIENT, "platform_unavailable"),
        (6001, None, ErrorClass.TRANSIENT, "platform_unavailable"),
    ],
)
def test_the_graph_error_tables_classify_codes_and_subcodes(
    provider: GraphProvider, code: int, subcode: int | None, error_class: ErrorClass, name: str
) -> None:
    error: dict[str, object] = {"message": "m", "type": "OAuthException", "code": code}
    if subcode is not None:
        error["error_subcode"] = subcode

    classified = classify(provider, 400, error)

    assert (classified.error_class, classified.code) == (error_class, name)


@pytest.mark.parametrize("name", ["media_not_ready", "media_fetch_failed", "container_expired", "container_missing"])
def test_failures_that_cannot_have_created_a_post_are_not_ambiguous(provider: GraphProvider, name: str) -> None:
    codes = {
        "media_not_ready": (9007, 2207027),
        "media_fetch_failed": (9004, 2207052),
        "container_expired": (-2, 2207020),
        "container_missing": (24, 2207008),
    }
    code, subcode = codes[name]

    classified = classify(provider, 400, {"message": "m", "code": code, "error_subcode": subcode})

    assert classified.error_class is ErrorClass.TRANSIENT
    assert not classified.ambiguous


@pytest.mark.parametrize("code", [1, 2, -1, 6001])
def test_unknown_service_failures_stay_ambiguous_so_a_publish_is_never_retried_blindly(
    provider: GraphProvider, code: int
) -> None:
    classified = classify(provider, 500, {"message": "m", "code": code})

    assert classified.error_class is ErrorClass.TRANSIENT
    assert classified.ambiguous


@pytest.mark.parametrize(
    ("status", "expected"),
    [(401, ErrorClass.AUTH), (429, ErrorClass.RATE_LIMITED), (500, ErrorClass.TRANSIENT), (503, ErrorClass.TRANSIENT)],
)
def test_unlisted_codes_fall_back_to_the_http_status(
    provider: GraphProvider, status: int, expected: ErrorClass
) -> None:
    classified = classify(provider, status, {"message": "m", "code": 999_999})

    assert classified.error_class is expected


def test_a_body_that_is_not_json_falls_back_to_the_http_status(provider: GraphProvider) -> None:
    failure = graph_failure(SafeResponse(502, httpx.Headers(), b"<html>bad gateway</html>", URL))

    classified = provider.classify_error(failure, Stage.PUBLISH)

    assert (classified.error_class, classified.ambiguous) == (ErrorClass.TRANSIENT, True)


def test_rate_limits_wait_for_the_estimated_regain_time_of_the_business_usage_header(provider: GraphProvider) -> None:
    usage = {
        "17841400000": [
            {"type": "instagram", "call_count": 100, "estimated_time_to_regain_access": 12},
            {"type": "instagram", "call_count": 90, "estimated_time_to_regain_access": 25},
        ],
        "other": [{"type": "pages", "estimated_time_to_regain_access": 3}],
    }

    classified = classify(
        provider,
        400,
        {"message": "m", "code": 80002},
        {"X-Business-Use-Case-Usage": orjson.dumps(usage).decode()},
    )

    assert classified.error_class is ErrorClass.RATE_LIMITED
    assert classified.retry_after == timedelta(minutes=25)


def test_the_regain_time_is_capped_and_ignores_garbage() -> None:
    capped = {"1": [{"estimated_time_to_regain_access": 100_000}]}

    assert regain_wait({"x-business-use-case-usage": orjson.dumps(capped).decode()}) == timedelta(hours=24)
    assert regain_wait({"x-business-use-case-usage": "not json"}) is None
    assert regain_wait({"x-business-use-case-usage": '{"1": [{"estimated_time_to_regain_access": 0}]}'}) is None
    assert regain_wait({}) is None


def test_a_rate_limit_without_hints_uses_the_default_wait_and_a_retry_after_header_when_present(
    provider: GraphProvider,
) -> None:
    bare = classify(provider, 400, {"message": "m", "code": 613})
    headed = classify(provider, 429, {"message": "m", "code": 613}, {"Retry-After": "90"})

    assert bare.retry_after == timedelta(minutes=15)
    assert headed.retry_after == timedelta(seconds=90)


def test_the_daily_publishing_limit_waits_a_day(provider: GraphProvider) -> None:
    classified = classify(provider, 400, {"message": "m", "code": 9, "error_subcode": 2207042})

    assert classified.retry_after == timedelta(hours=24)
    assert not classified.ambiguous


def test_the_messages_of_failures_never_carry_tokens(provider: GraphProvider) -> None:
    token = "EAAB" + "z" * 60
    classified = classify(provider, 400, {"message": f"Invalid OAuth access token {token}", "code": 190})

    assert token not in classified.message


def test_user_messages_are_preferred_over_developer_messages() -> None:
    failure = graph_failure(
        response(400, {"error": {"message": "dev text", "error_user_msg": "Friendly text", "code": 100}})
    )

    assert failure.message == "Friendly text"
    assert failure.platform_code == "100"
    assert failure.status_code == 400


def test_a_string_error_and_the_threads_token_error_shape_are_both_understood() -> None:
    plain = graph_failure(response(400, {"error": "invalid_request", "error_description": "Bad code"}))
    threads = graph_failure(response(400, {"error_type": "OAuthException", "code": 400, "error_message": "Bad code"}))

    assert plain.message == "Bad code"
    assert threads.message == "Bad code"
    assert plain.platform_code is None
    assert threads.platform_code is None


class Echo(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str


def test_a_successful_answer_that_cannot_be_read_is_an_ambiguous_platform_error(provider: GraphProvider) -> None:
    with pytest.raises(ProviderCallError) as raised:
        read_model(response(200, {"unexpected": True}), Echo)

    classified = provider.classify_error(raised.value, Stage.PUBLISH)
    assert (classified.error_class, classified.ambiguous) == (ErrorClass.TRANSIENT, True)


def test_a_200_answer_carrying_an_error_object_is_treated_as_the_error() -> None:
    with pytest.raises(ProviderCallError) as raised:
        read_model(response(200, {"error": {"message": "m", "code": 190}}), Echo)

    assert raised.value.platform_code == "190"


def test_lookup_resolves_subcodes_before_codes_and_ignores_unknown_values() -> None:
    spam = lookup_error("4/2207051")
    throttled = lookup_error("4")
    assert spam is not None
    assert throttled is not None
    assert (spam.code, throttled.code) == ("flagged_as_spam", "app_rate_limited")
    assert lookup_error("not-a-code") is None
    assert lookup_error("123456789") is None


def test_transport_failures_stay_transient_and_ambiguous(provider: GraphProvider) -> None:
    classified = provider.classify_error(ProviderCallError("lost", transport=True), Stage.PUBLISH)

    assert (classified.error_class, classified.ambiguous) == (ErrorClass.TRANSIENT, True)


def test_threads_uses_the_same_tables_plus_its_own_names() -> None:
    threads, _ = build(ThreadsProvider, GraphScript())

    classified = classify(threads, 400, {"message": "m", "code": 4})
    named = threads.classify_error(ProviderCallError("m", platform_code="FAILED_DOWNLOADING_VIDEO"), Stage.UPLOAD)

    assert classified.error_class is ErrorClass.RATE_LIMITED
    assert named.code == "media_fetch_failed"


def test_captions_are_composed_with_normalized_hashtags() -> None:
    assert compose_text("  Hello  ", ("a b", "#c", " ", "#")) == "Hello\n\n#ab #c"
    assert compose_text(None, ("x",)) == "#x"
    assert compose_text("Only text", ()) == "Only text"
    assert compose_text("", ()) == ""
    assert normalize_hashtag("##tag") == "#tag"


def test_posts_match_a_caption_by_prefix_ignoring_case_and_whitespace() -> None:
    assert caption_matches("How  tides work", "how tides\nwork\n\n#physics")
    assert not caption_matches("How tides work", "Another post")
    assert not caption_matches("   ", "anything")
    assert not caption_matches(None, "anything")
    assert not caption_matches("x", None)


def test_graph_timestamps_are_parsed_with_or_without_an_offset() -> None:
    assert parse_graph_time("2026-11-02T10:00:00+0000") == datetime(2026, 11, 2, 10, 0, tzinfo=UTC)
    assert parse_graph_time("2026-11-02T10:00:00") == datetime(2026, 11, 2, 10, 0, tzinfo=UTC)
    assert parse_graph_time("garbage") is None
    assert parse_graph_time(None) is None
    start = datetime(2026, 11, 2, 10, 0, tzinfo=UTC)
    assert in_window(start, start, start)
    assert not in_window(None, start, start)


def test_a_container_needs_replacing_only_when_missing_or_terminal() -> None:
    assert needs_new_container(UploadHandle(), "containerId")
    assert not needs_new_container(UploadHandle(state={"containerId": "c"}), "containerId")
    assert not needs_new_container(
        UploadHandle(state={"containerId": "c", "containerStatus": "IN_PROGRESS"}), "containerId"
    )
    assert needs_new_container(UploadHandle(state={"containerId": "c", "containerStatus": "ERROR"}), "containerId")
    assert needs_new_container(UploadHandle(state={"containerId": "c", "containerStatus": "EXPIRED"}), "containerId")
