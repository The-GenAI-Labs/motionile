import hashlib
from datetime import UTC, datetime

import pytest

from motionile.engine.safety import ClassifierVerdict, HashMatchVerdict, ScanContext, SubjectType
from motionile.engine.safety.child_safety import (
    FakeChildSafetyScanner,
    FakeChildSafetyVerdict,
    UnconfiguredChildSafetyScanner,
    fake_marker,
)

CHECKED_AT = datetime(2026, 11, 6, 9, 0, tzinfo=UTC)
CONTEXT = ScanContext(SubjectType.LOGO, None)
IMAGE = b"\x89PNG\r\n\x1a\nordinary pixels"


def scanner(verdicts: dict[str, FakeChildSafetyVerdict] | None = None) -> FakeChildSafetyScanner:
    return FakeChildSafetyScanner(verdicts=verdicts or {}, now=lambda: CHECKED_AT)


async def test_ordinary_images_are_benign() -> None:
    fake = scanner()

    result = await fake.scan_image(IMAGE, "image/png", CONTEXT)

    assert result.provider == "fake"
    assert result.hash_verdict is HashMatchVerdict.NO_MATCH
    assert result.classifier_verdict is ClassifierVerdict.BENIGN
    assert result.media_sha256 == hashlib.sha256(IMAGE).hexdigest()
    assert result.checked_at == CHECKED_AT
    assert fake.contexts == [CONTEXT]


@pytest.mark.parametrize(
    ("verdict", "is_match", "is_unavailable", "classifier"),
    [
        ("hash_match", True, False, ClassifierVerdict.UNSCORABLE),
        ("suspected", True, False, ClassifierVerdict.SUSPECTED_CSAM),
        ("adult", False, False, ClassifierVerdict.ADULT),
        ("unscorable", False, False, ClassifierVerdict.UNSCORABLE),
        ("unavailable", False, True, ClassifierVerdict.UNAVAILABLE),
    ],
)
async def test_markers_inside_the_bytes_select_a_verdict(
    verdict: FakeChildSafetyVerdict, is_match: bool, is_unavailable: bool, classifier: ClassifierVerdict
) -> None:
    data = IMAGE + b"tEXt" + fake_marker(verdict)

    result = await scanner().scan_image(data, "image/png", CONTEXT)

    assert result.is_match is is_match
    assert result.is_unavailable is is_unavailable
    assert result.classifier_verdict is classifier


async def test_verdicts_can_be_keyed_by_sha256() -> None:
    fake = scanner({hashlib.sha256(IMAGE).hexdigest(): "hash_match"})

    result = await fake.scan_image(IMAGE, "image/png", CONTEXT)

    assert result.hash_verdict is HashMatchVerdict.MATCH
    assert result.matches[0].match_kind == "csam"


async def test_an_unconfigured_provider_is_always_unavailable() -> None:
    result = await UnconfiguredChildSafetyScanner("photodna", now=lambda: CHECKED_AT).scan_image(
        IMAGE, "image/png", CONTEXT
    )

    assert result.provider == "photodna"
    assert result.is_unavailable
    assert not result.is_match


def test_unconfigured_provider_names_must_be_identifiers() -> None:
    with pytest.raises(ValueError, match="lowercase identifier"):
        UnconfiguredChildSafetyScanner("Not Valid")


async def test_the_fake_keeps_only_a_bounded_history() -> None:
    fake = scanner()

    for _ in range(100):
        await fake.scan_image(IMAGE, "image/png", CONTEXT)

    assert len(fake.contexts) == 64
