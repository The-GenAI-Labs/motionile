import pytest

from motionile.engine.provenance import AiDisclosure, DisclosureInputs, DisclosureMethod, PlatformDisclosure


def test_the_disclosure_values_match_the_job_and_target_checks() -> None:
    assert [value.value for value in AiDisclosure] == ["ai_assisted", "realistic_synthetic"]
    assert [method.value for method in DisclosureMethod] == [
        "platform_field",
        "caption_line",
        "article_line",
        "content_credentials",
        "creator_in_app",
    ]


def test_disclosure_inputs_reject_negative_counts() -> None:
    assert not DisclosureInputs(0, 0, cloned_voice=False).cloned_voice
    with pytest.raises(ValueError, match="negative"):
        DisclosureInputs(-1, 0, cloned_voice=False)


def test_a_required_platform_field_is_applied_and_locked() -> None:
    disclosure = PlatformDisclosure(
        "youtube",
        "status.containsSyntheticMedia",
        value=True,
        required=True,
        locked=True,
        method=DisclosureMethod.PLATFORM_FIELD,
    )

    assert disclosure.locked


def test_an_optional_caption_line_names_no_field() -> None:
    disclosure = PlatformDisclosure(
        "linkedin", None, value=False, required=False, locked=False, method=DisclosureMethod.CAPTION_LINE
    )

    assert disclosure.field is None


FIELD = DisclosureMethod.PLATFORM_FIELD
CAPTION = DisclosureMethod.CAPTION_LINE


@pytest.mark.parametrize(
    ("disclosure", "message"),
    [
        (("youtube", None, True, True, True, FIELD), "platform field"),
        (("linkedin", "commentary", True, False, False, CAPTION), "platform field"),
        (("x", "made_with_ai", True, True, False, FIELD), "locked"),
        (("x", "made_with_ai", False, True, True, FIELD), "always applied"),
        (("X", "made_with_ai", True, False, False, FIELD), "platform key"),
        (("x", "made with ai", True, False, False, FIELD), "field name"),
    ],
)
def test_inconsistent_platform_disclosures_are_rejected(
    disclosure: tuple[str, str | None, bool, bool, bool, DisclosureMethod], message: str
) -> None:
    platform, field, value, required, locked, method = disclosure

    with pytest.raises(ValueError, match=message):
        PlatformDisclosure(platform, field, value=value, required=required, locked=locked, method=method)
