from datetime import date
from pathlib import Path

import pytest

from motionile.modules.publishing import CountingMethod, Platform, PlatformSpecSeed, load_spec_directory
from motionile.modules.publishing.providers import youtube

SEED_DIRECTORY = Path(__file__).resolve().parents[4] / "seeds" / "platform_specs"
VERIFIED_ON = date(2026, 11, 2)


def seed_of(platform: Platform) -> PlatformSpecSeed:
    return next(seed for seed in load_spec_directory(SEED_DIRECTORY) if seed.platform is platform)


def test_the_youtube_spec_matches_the_limits_the_provider_enforces() -> None:
    seed = seed_of(Platform.YOUTUBE)

    assert seed.title_max_chars == youtube.MAX_TITLE_CHARS
    assert seed.caption_max_chars == youtube.MAX_DESCRIPTION_BYTES
    assert seed.counting_method is CountingMethod.BYTES
    assert seed.hashtag_max == youtube.MAX_HASHTAGS
    assert seed.rate_limit_per_day == 100
    assert seed.account_limit_per_day is None
    assert seed.api_version == "v3"
    assert seed.required_settings == ["privacy_status", "made_for_kids", "category_id"]


def test_the_youtube_duration_and_size_limits_are_the_conservative_documented_ones() -> None:
    seed = seed_of(Platform.YOUTUBE)

    assert seed.max_duration_ms == 15 * 60 * 1000
    assert seed.max_size_bytes == 256 * 1024**3


@pytest.mark.parametrize("platform", [Platform.YOUTUBE, Platform.BLOGGER])
def test_google_specs_cite_official_sources_and_the_verification_date(platform: Platform) -> None:
    seed = seed_of(platform)

    assert seed.metadata.verified_on == VERIFIED_ON
    assert seed.metadata.notes
    assert all(
        url.startswith(
            ("https://developers.google.com/", "https://support.google.com/", "https://blogger.googleapis.com/")
        )
        for url in seed.metadata.source_urls
    )


def test_the_blogger_spec_marks_its_unpublished_limits_as_motionile_throttles() -> None:
    seed = seed_of(Platform.BLOGGER)

    assert seed.content_kind.value == "article"
    assert seed.required_settings == []
    assert seed.api_version == "v3"
    assert any("conservative Motionile limits" in note for note in seed.metadata.notes)
