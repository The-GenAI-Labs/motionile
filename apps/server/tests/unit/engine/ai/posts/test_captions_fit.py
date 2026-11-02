from dataclasses import replace

from tests.unit.engine.ai.posts.support import limits, material

from motionile.engine.ai.captions import (
    Adjustment,
    CaptionOutput,
    FitContext,
    IssueCode,
    build_chapters,
    fit_output,
    profile_for,
    render_chapters,
)


def output(
    caption: str = "A clear look at how a request travels.",
    *,
    title: str | None = None,
    hashtags: list[str] | None = None,
    chapters: list[dict[str, str]] | None = None,
) -> CaptionOutput:
    return CaptionOutput.model_validate(
        {"title": title, "caption": caption, "hashtags": hashtags or [], "chapters": chapters or []}
    )


def test_a_caption_inside_every_limit_is_returned_as_written() -> None:
    context = FitContext(material(), limits("x", hashtag_max=2), profile_for("x"))

    result = fit_output(output(hashtags=["#Requests", "http"]), context)

    assert result.issues == ()
    assert result.draft.text == "A clear look at how a request travels.\n\n#Requests #http"
    assert result.draft.hashtags == ["Requests", "http"]
    assert result.draft.length == len(result.draft.text)
    assert result.draft.limit == 280
    assert result.draft.adjustments == []


def test_hashtags_over_the_maximum_are_dropped_from_the_end() -> None:
    context = FitContext(material(), limits("instagram", caption_max=2200, hashtag_max=3), profile_for("instagram"))

    result = fit_output(output(hashtags=["a1", "b1", "c1", "d1", "e1"]), context)

    assert result.draft.hashtags == ["a1", "b1", "c1"]
    assert Adjustment.HASHTAGS_TRIMMED in result.draft.adjustments
    assert result.issues == ()


def test_invalid_and_duplicate_hashtags_are_cleaned_without_a_model_retry() -> None:
    context = FitContext(material(), limits("tiktok", caption_max=500, hashtag_max=5), profile_for("tiktok"))

    result = fit_output(output(hashtags=["#ok", "OK", "123", "two words", "!!"]), context)

    assert result.draft.hashtags == ["ok", "twowords"]
    assert Adjustment.HASHTAGS_CLEANED in result.draft.adjustments
    assert result.issues == ()


def test_a_platform_without_a_hashtag_maximum_still_has_a_cap() -> None:
    context = FitContext(material(), limits("generic", caption_max=5000), profile_for("generic"))

    result = fit_output(output(hashtags=[f"tag{index}x" for index in range(40)]), context)

    assert len(result.draft.hashtags) == 30


def test_a_zero_hashtag_maximum_removes_every_hashtag() -> None:
    context = FitContext(material(), limits("linkedin", caption_max=3000, hashtag_max=0), profile_for("linkedin"))

    result = fit_output(output(hashtags=["a1", "b1"]), context)

    assert result.draft.hashtags == []
    assert result.draft.text == result.draft.caption


def test_hashtags_are_dropped_before_the_caption_when_only_they_push_it_over() -> None:
    body = "x" * 96
    context = FitContext(material(), limits("x", caption_max=100, hashtag_max=5), profile_for("x"))

    result = fit_output(output(body, hashtags=["alpha", "beta", "gamma"]), context)

    assert result.draft.caption == body
    assert result.draft.hashtags == []
    assert result.issues == ()
    assert result.draft.length == 96


def test_some_hashtags_survive_when_the_room_allows() -> None:
    body = "x" * 80
    context = FitContext(material(), limits("x", caption_max=100, hashtag_max=5), profile_for("x"))

    result = fit_output(output(body, hashtags=["alpha", "beta", "gamma"]), context)

    assert result.draft.hashtags == ["alpha", "beta"]
    assert result.draft.length <= 100


def test_a_caption_over_the_limit_is_reported_and_trimmed_to_fit() -> None:
    body = "This sentence is short. " + "And this one keeps going for much longer than allowed " * 10
    context = FitContext(material(), limits("x", caption_max=120), profile_for("x"))

    result = fit_output(output(body, hashtags=["alpha"]), context)

    assert [issue.code for issue in result.issues] == [IssueCode.CAPTION_TOO_LONG]
    assert result.draft.length <= 120
    assert result.draft.hashtags == []
    assert Adjustment.CAPTION_TRIMMED in result.draft.adjustments


def test_the_limit_is_measured_with_the_counting_rule_of_the_platform() -> None:
    body = "café " * 30
    context = FitContext(material(), limits("youtube", caption_max=100, counting="bytes"), profile_for("youtube"))

    result = fit_output(output(body), context)

    assert len(result.draft.text.encode("utf-8")) <= 100
    assert result.draft.length == len(result.draft.text.encode("utf-8"))


def test_a_title_over_the_limit_is_reported_and_trimmed() -> None:
    context = FitContext(material(), limits("youtube", caption_max=5000, title_max=20), profile_for("youtube"))

    result = fit_output(output(title="A very long title that cannot fit in twenty"), context)

    assert [issue.code for issue in result.issues] == [IssueCode.TITLE_TOO_LONG]
    assert result.draft.title is not None
    assert len(result.draft.title) <= 20
    assert Adjustment.TITLE_TRIMMED in result.draft.adjustments


def test_a_missing_title_is_reported_and_replaced_by_the_video_title() -> None:
    context = FitContext(material(), limits("youtube", caption_max=5000, title_max=100), profile_for("youtube"))

    result = fit_output(output(title=None), context)

    assert [issue.code for issue in result.issues] == [IssueCode.MISSING_TITLE]
    assert result.draft.title == "How a request travels"


def test_a_platform_without_titles_never_returns_one() -> None:
    context = FitContext(material(), limits("x"), profile_for("x"))

    assert fit_output(output(title="Ignored"), context).draft.title is None


def test_a_title_is_one_line_and_free_of_forbidden_characters() -> None:
    context = FitContext(material(), limits("youtube", caption_max=5000, title_max=100), profile_for("youtube"))

    result = fit_output(output(title="How <b>requests</b>\ntravel"), context)

    assert result.draft.title == "How brequests/b travel"


def test_numbers_that_the_video_never_states_are_reported_and_their_sentences_removed() -> None:
    context = FitContext(material(), limits("x", caption_max=2000), profile_for("x"))

    result = fit_output(output("Learn how requests travel. Over 5000 people loved it. See for yourself."), context)

    assert [(issue.code, issue.detail) for issue in result.issues] == [(IssueCode.UNSUPPORTED_NUMBER, "5000")]
    assert result.draft.caption == "Learn how requests travel. See for yourself."
    assert Adjustment.CLAIMS_REMOVED in result.draft.adjustments


def test_a_caption_made_only_of_unsupported_claims_falls_back_to_the_video_summary() -> None:
    context = FitContext(material(), limits("x", caption_max=2000), profile_for("x"))

    result = fit_output(output("Only 99 percent know this."), context)

    assert result.draft.caption == "A request goes from a browser to a server and back."
    assert Adjustment.CAPTION_REPLACED in result.draft.adjustments


def test_numbers_from_the_duration_and_the_scene_count_are_allowed() -> None:
    context = FitContext(material(), limits("x", caption_max=2000), profile_for("x"))

    result = fit_output(output("A 60 second tour of 4 steps."), context)

    assert result.issues == ()


def test_links_are_removed_from_the_caption() -> None:
    context = FitContext(material(), limits("x", caption_max=2000), profile_for("x"))

    result = fit_output(output("Watch now https://example.org/video and see www.example.org too."), context)

    assert result.draft.caption == "Watch now and see too."
    assert Adjustment.LINKS_REMOVED in result.draft.adjustments


def test_youtube_chapters_come_from_the_scene_boundaries_and_follow_the_description() -> None:
    context = FitContext(material(), limits("youtube", caption_max=5000, title_max=100), profile_for("youtube"))
    chapters = [{"sceneId": "hook", "title": "The hook"}, {"sceneId": "handle", "title": "Handling it"}]

    result = fit_output(output("Description.", title="Title", hashtags=["http"], chapters=chapters), context)

    assert result.draft.caption == (
        "Description.\n\n0:00 The hook\n0:15 Goal of route\n0:30 Handling it\n0:45 Goal of recap"
    )
    assert result.draft.text.endswith("\n\n#http")
    assert Adjustment.CHAPTERS_ADDED in result.draft.adjustments


def test_chapters_count_toward_the_description_limit() -> None:
    context = FitContext(material(), limits("youtube", caption_max=120, title_max=100), profile_for("youtube"))

    result = fit_output(output("A long description. " * 20, title="Title"), context)

    assert result.draft.length <= 120
    assert result.draft.caption.endswith("0:45 Goal of recap")
    assert [issue.code for issue in result.issues] == [IssueCode.CAPTION_TOO_LONG]


def test_chapters_are_left_out_when_they_alone_exceed_the_limit() -> None:
    context = FitContext(material(), limits("youtube", caption_max=30, title_max=100), profile_for("youtube"))

    result = fit_output(output("Description text here.", title="Title"), context)

    assert Adjustment.CHAPTERS_OMITTED in result.draft.adjustments
    assert result.draft.length <= 30
    assert "0:00" not in result.draft.caption


def test_platforms_without_chapters_do_not_get_a_chapter_list() -> None:
    context = FitContext(material(), limits("linkedin", caption_max=3000), profile_for("linkedin"))

    result = fit_output(output("A professional note.", chapters=[{"sceneId": "hook", "title": "Hook"}]), context)

    assert "0:00" not in result.draft.caption


def test_blog_platforms_keep_hashtags_out_of_the_text() -> None:
    context = FitContext(
        material(), limits("devto", caption_max=300, title_max=128, hashtag_max=4), profile_for("devto")
    )

    result = fit_output(output("A post about requests.", title="Requests", hashtags=["http", "web"]), context)

    assert result.draft.text == "A post about requests."
    assert result.draft.hashtags == ["http", "web"]


def test_chapter_building_needs_three_chapters_of_ten_seconds() -> None:
    short = material().scenes[:2]

    assert build_chapters(short, {}) == []


def test_short_scenes_are_merged_into_the_chapter_before_them() -> None:
    base = material().scenes
    scenes = (
        base[0],
        replace(base[1], start_ms=15_000, duration_ms=4_000),
        replace(base[2], start_ms=19_000, duration_ms=20_000),
        replace(base[3], start_ms=39_000, duration_ms=20_000),
    )

    rendered = render_chapters(build_chapters(scenes, {}))

    assert rendered.splitlines() == ["0:00 Goal of hook", "0:15 Goal of route", "0:39 Goal of recap"]


def test_a_closing_scene_shorter_than_ten_seconds_joins_the_previous_chapter() -> None:
    base = material().scenes
    scenes = (
        base[0],
        base[1],
        base[2],
        replace(base[3], duration_ms=6_000),
    )

    assert [chapter.scene_id for chapter in build_chapters(scenes, {})] == ["hook", "route", "handle"]
