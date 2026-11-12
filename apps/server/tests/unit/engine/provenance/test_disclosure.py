import itertools

import pytest

from motionile.engine.provenance import AiDisclosure, DisclosureInputs, DisclosureMethod
from motionile.engine.provenance.disclosure import (
    PLATFORM_RULES,
    UnknownDisclosurePlatformError,
    article_line,
    caption_line,
    compute_disclosure,
    disclosure_line,
    labels_from_content_credentials,
    platform_disclosure,
)

ASSISTED = AiDisclosure.AI_ASSISTED
REALISTIC = AiDisclosure.REALISTIC_SYNTHETIC


@pytest.mark.parametrize(("images", "clips", "cloned"), list(itertools.product((0, 1, 3), (0, 1, 2), (False, True))))
def test_disclosure_is_realistic_when_any_realistic_input_is_used(images: int, clips: int, cloned: bool) -> None:
    result = compute_disclosure(DisclosureInputs(images, clips, cloned))

    expected = REALISTIC if images or clips or cloned else ASSISTED
    assert result is expected


def test_negative_counts_are_refused() -> None:
    with pytest.raises(ValueError, match="negative"):
        DisclosureInputs(-1, 0, cloned_voice=False)


@pytest.mark.parametrize(
    ("platform", "field", "assisted_value"),
    [
        ("youtube", "status.containsSyntheticMedia", False),
        ("instagram", "is_ai_generated", True),
        ("facebook", "is_ai_generated", True),
        ("threads", "is_made_with_ai", True),
        ("tiktok", "post_info.is_aigc", True),
        ("x", "made_with_ai", True),
    ],
)
def test_platform_fields_follow_the_mapping(platform: str, field: str, assisted_value: bool) -> None:
    assisted = platform_disclosure(ASSISTED, platform)
    realistic = platform_disclosure(REALISTIC, platform)

    assert (assisted.field, assisted.method) == (field, DisclosureMethod.PLATFORM_FIELD)
    assert (assisted.value, assisted.required, assisted.locked) == (assisted_value, False, False)
    assert (realistic.field, realistic.value, realistic.required, realistic.locked) == (field, True, True, True)


def test_linkedin_uses_a_caption_line_that_is_required_only_for_realistic_media() -> None:
    assisted = platform_disclosure(ASSISTED, "linkedin")
    realistic = platform_disclosure(REALISTIC, "linkedin")

    assert (assisted.method, assisted.field, assisted.value, assisted.required) == (
        DisclosureMethod.CAPTION_LINE,
        None,
        False,
        False,
    )
    assert (realistic.value, realistic.required, realistic.locked) == (True, True, True)


def test_devto_always_requires_the_article_line() -> None:
    for disclosure in AiDisclosure:
        rule = platform_disclosure(disclosure, "devto")
        assert (rule.method, rule.value, rule.required, rule.locked) == (
            DisclosureMethod.ARTICLE_LINE,
            True,
            True,
            True,
        )


@pytest.mark.parametrize("platform", ["hashnode", "blogger", "wordpress", "ghost"])
def test_other_blogs_default_to_the_article_line(platform: str) -> None:
    assisted = platform_disclosure(ASSISTED, platform)
    realistic = platform_disclosure(REALISTIC, platform)

    assert (assisted.method, assisted.value, assisted.required) == (DisclosureMethod.ARTICLE_LINE, True, False)
    assert realistic.required


def test_tiktok_inbox_uploads_leave_the_label_to_the_creator() -> None:
    assisted = platform_disclosure(ASSISTED, "tiktok", inbox_upload=True)
    realistic = platform_disclosure(REALISTIC, "tiktok", inbox_upload=True)

    assert (assisted.method, assisted.field, assisted.required) == (DisclosureMethod.CREATOR_IN_APP, None, False)
    assert (realistic.method, realistic.required, realistic.locked) == (DisclosureMethod.CREATOR_IN_APP, True, True)


def test_inbox_uploads_exist_only_on_tiktok() -> None:
    with pytest.raises(UnknownDisclosurePlatformError):
        platform_disclosure(ASSISTED, "youtube", inbox_upload=True)


def test_an_unknown_platform_has_no_rule() -> None:
    with pytest.raises(UnknownDisclosurePlatformError):
        platform_disclosure(ASSISTED, "myspace")


def test_every_rule_produces_a_consistent_disclosure() -> None:
    for platform, disclosure in itertools.product(PLATFORM_RULES, AiDisclosure):
        rule = platform_disclosure(disclosure, platform)
        assert rule.locked == rule.required
        assert not rule.required or rule.value


def test_lines_name_realistic_media_only_when_it_is_used() -> None:
    assert "realistic" not in caption_line(ASSISTED)
    assert "realistic" in caption_line(REALISTIC)
    assert article_line(ASSISTED) == "This article was created with the help of AI."
    assert "realistic" in article_line(REALISTIC)
    assert disclosure_line(ASSISTED, DisclosureMethod.CAPTION_LINE) == caption_line(ASSISTED)
    assert disclosure_line(ASSISTED, DisclosureMethod.ARTICLE_LINE) == article_line(ASSISTED)
    assert disclosure_line(ASSISTED, DisclosureMethod.PLATFORM_FIELD) is None


def test_platforms_that_read_content_credentials_are_known() -> None:
    assert labels_from_content_credentials("youtube")
    assert labels_from_content_credentials("linkedin")
    assert not labels_from_content_credentials("devto")
