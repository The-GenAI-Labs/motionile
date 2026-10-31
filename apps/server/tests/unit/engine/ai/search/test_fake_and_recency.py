from collections.abc import Sequence
from datetime import date

import pytest

from motionile.engine.ai.search import (
    FakeSearchProvider,
    RecencyDecision,
    SearchCall,
    SearchProvider,
    SearchResult,
    decide_recency_heuristics,
)

TODAY = date(2026, 10, 31)


def result(url: str, title: str = "t") -> SearchResult:
    return SearchResult(title=title, url=url, snippet="s")


async def test_fixtures_are_keyed_by_normalized_query() -> None:
    fixture = [result("https://a.example/1"), result("https://b.example/2")]
    provider: SearchProvider = FakeSearchProvider({"How do tides work": fixture})

    assert await provider.search("  how DO tides   work ", max_results=5) == fixture


async def test_unknown_queries_return_nothing_by_default() -> None:
    assert await FakeSearchProvider({}).search("anything", max_results=3) == []


async def test_a_fallback_can_generate_results_deterministically() -> None:
    def fallback(query: str) -> Sequence[SearchResult]:
        return [result(f"https://fixtures.test/{query.replace(' ', '-')}", query)]

    provider = FakeSearchProvider({}, fallback=fallback)

    first = await provider.search("solar eclipse", max_results=3)
    second = await provider.search("solar eclipse", max_results=3)

    assert first == second == [result("https://fixtures.test/solar-eclipse", "solar eclipse")]


async def test_results_honour_limits_and_domain_filters() -> None:
    fixture = [result(f"https://site{index}.example/p") for index in range(6)]
    provider = FakeSearchProvider({"q": fixture})

    assert len(await provider.search("q", max_results=2)) == 2
    excluded = await provider.search("q", max_results=10, exclude_domains=["site0.example"])
    assert "https://site0.example/p" not in [item.url for item in excluded]
    included = await provider.search("q", max_results=10, include_domains=["site3.example"])
    assert [item.url for item in included] == ["https://site3.example/p"]


async def test_calls_are_recorded_for_assertions() -> None:
    provider = FakeSearchProvider({})

    await provider.search("tides", max_results=4, include_domains=["a.org"], exclude_domains=["b.org"])

    assert provider.calls == [SearchCall("tides", 4, True, ("a.org",), ("b.org",))]


async def test_invalid_requests_are_rejected_like_the_real_providers() -> None:
    provider = FakeSearchProvider({})

    with pytest.raises(ValueError, match="search query"):
        await provider.search(" ", max_results=3)
    with pytest.raises(ValueError, match="max_results"):
        await provider.search("tides", max_results=0)


@pytest.mark.parametrize(
    "query",
    [
        "latest iPhone release",
        "What is the current price of gold?",
        "Python 3.14 new features",
        "best laptops 2026",
        "Top phones of 2025",
        "news about the election today",
        "Who is the current CEO of Microsoft",
        "bitcoin price right now",
        "weather in Mumbai",
        "React v19.2 changelog",
        "what happened this week in AI",
        "next.js release date",
        "\u0906\u091c \u0915\u0940 \u0924\u093e\u091c\u093c\u093e \u0916\u092c\u0930",
    ],
)
def test_obviously_time_sensitive_queries_say_yes(query: str) -> None:
    assert decide_recency_heuristics(query, None, today=TODAY) is RecencyDecision.YES


@pytest.mark.parametrize(
    "query",
    [
        "How does photosynthesis work?",
        "Explain the Pythagorean theorem",
        "History of the Roman Empire",
        "What is a prime number",
        "Why is the sky blue",
        "The French Revolution in 1789",
        "Basics of algebra",
        "Introduction to calculus",
        "Newton's laws of motion",
    ],
)
def test_obviously_timeless_queries_say_no(query: str) -> None:
    assert decide_recency_heuristics(query, None, today=TODAY) is RecencyDecision.NO


@pytest.mark.parametrize(
    "query",
    [
        "Why people love cricket",
        "Explain microservices to a beginner",
        "The story of a lighthouse keeper",
        "Impact of social media on teenagers",
    ],
)
def test_ambiguous_queries_are_left_to_the_model(query: str) -> None:
    assert decide_recency_heuristics(query, None, today=TODAY) is RecencyDecision.UNSURE


def test_the_topic_is_considered_too() -> None:
    assert decide_recency_heuristics("Explain it simply", "Latest GPU prices", today=TODAY) is RecencyDecision.YES
    assert decide_recency_heuristics("Explain it simply", "Photosynthesis basics", today=TODAY) is RecencyDecision.NO


def test_years_are_judged_against_today() -> None:
    assert decide_recency_heuristics("Best phones of 2025", None, today=TODAY) is RecencyDecision.YES
    assert decide_recency_heuristics("Best phones of 2019", None, today=TODAY) is RecencyDecision.NO
    assert decide_recency_heuristics("Best phones of 2019", None, today=date(2020, 1, 5)) is RecencyDecision.YES


def test_time_sensitive_words_override_timeless_ones() -> None:
    assert decide_recency_heuristics("History of the latest Mars mission", None, today=TODAY) is RecencyDecision.YES
