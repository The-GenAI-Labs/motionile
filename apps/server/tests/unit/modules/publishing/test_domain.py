import pytest

from motionile.core.config import PUBLISHING_CLIENT_GROUPS
from motionile.modules.platform.registry import PUBLISHING_PLATFORMS, SETTINGS
from motionile.modules.publishing import (
    API_KEY_PLATFORMS,
    ARTICLE_PLATFORMS,
    OAUTH_PLATFORMS,
    OAUTH_SCOPES,
    PUBLICATION_TRANSITIONS,
    TARGET_TRANSITIONS,
    ConnectionKind,
    ContentKind,
    InvalidTransitionError,
    Platform,
    PublicationStatus,
    TargetStatus,
    can_move_publication,
    can_move_target,
    derive_publication_status,
    require_publication_transition,
    require_target_transition,
)

P = PublicationStatus
T = TargetStatus

ALLOWED_PUBLICATION_MOVES = {
    (P.DRAFT, P.SCHEDULED),
    (P.DRAFT, P.PUBLISHING),
    (P.DRAFT, P.CANCELLED),
    (P.SCHEDULED, P.DRAFT),
    (P.SCHEDULED, P.PUBLISHING),
    (P.SCHEDULED, P.CANCELLED),
    (P.PUBLISHING, P.COMPLETED),
    (P.PUBLISHING, P.PARTIALLY_FAILED),
    (P.PUBLISHING, P.FAILED),
    (P.PARTIALLY_FAILED, P.PUBLISHING),
    (P.PARTIALLY_FAILED, P.COMPLETED),
    (P.PARTIALLY_FAILED, P.FAILED),
    (P.FAILED, P.PUBLISHING),
    (P.FAILED, P.COMPLETED),
    (P.FAILED, P.PARTIALLY_FAILED),
}
ALLOWED_TARGET_MOVES = {
    (T.PENDING, T.UPLOADING),
    (T.PENDING, T.FAILED),
    (T.PENDING, T.CANCELLED),
    (T.UPLOADING, T.PUBLISHING),
    (T.UPLOADING, T.PENDING),
    (T.UPLOADING, T.FAILED),
    (T.PUBLISHING, T.PUBLISHED),
    (T.PUBLISHING, T.UNKNOWN),
    (T.PUBLISHING, T.FAILED),
    (T.PUBLISHING, T.PENDING),
    (T.UNKNOWN, T.PUBLISHED),
    (T.UNKNOWN, T.FAILED),
    (T.UNKNOWN, T.PENDING),
    (T.FAILED, T.PENDING),
}


@pytest.mark.parametrize(("current", "target"), [(a, b) for a in PublicationStatus for b in PublicationStatus])
def test_every_publication_transition_is_decided_by_the_documented_table(
    current: PublicationStatus, target: PublicationStatus
) -> None:
    allowed = (current, target) in ALLOWED_PUBLICATION_MOVES

    assert can_move_publication(current, target) is allowed
    assert (target in PUBLICATION_TRANSITIONS[current]) is allowed
    if allowed:
        require_publication_transition(current, target)
    else:
        with pytest.raises(InvalidTransitionError, match=r"publications\.status"):
            require_publication_transition(current, target)


@pytest.mark.parametrize(("current", "target"), [(a, b) for a in TargetStatus for b in TargetStatus])
def test_every_target_transition_is_decided_by_the_documented_table(
    current: TargetStatus, target: TargetStatus
) -> None:
    allowed = (current, target) in ALLOWED_TARGET_MOVES

    assert can_move_target(current, target) is allowed
    assert (target in TARGET_TRANSITIONS[current]) is allowed
    if allowed:
        require_target_transition(current, target)
    else:
        with pytest.raises(InvalidTransitionError, match=r"publication_targets\.status"):
            require_target_transition(current, target)


def test_a_published_or_cancelled_target_never_moves_and_unknown_never_posts_again_blindly() -> None:
    assert TARGET_TRANSITIONS[T.PUBLISHED] == frozenset()
    assert TARGET_TRANSITIONS[T.CANCELLED] == frozenset()
    assert T.PUBLISHING not in TARGET_TRANSITIONS[T.UNKNOWN]
    assert T.UPLOADING not in TARGET_TRANSITIONS[T.UNKNOWN]


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        ([T.PUBLISHED], P.COMPLETED),
        ([T.PUBLISHED, T.PUBLISHED], P.COMPLETED),
        ([T.PUBLISHED, T.CANCELLED], P.COMPLETED),
        ([T.PUBLISHED, T.FAILED], P.PARTIALLY_FAILED),
        ([T.PUBLISHED, T.UNKNOWN], P.PARTIALLY_FAILED),
        ([T.FAILED, T.FAILED], P.FAILED),
        ([T.FAILED, T.UNKNOWN], P.FAILED),
        ([T.CANCELLED, T.CANCELLED], P.CANCELLED),
        ([T.PUBLISHED, T.PENDING], P.PUBLISHING),
        ([T.FAILED, T.UPLOADING], P.PUBLISHING),
        ([T.PUBLISHING], P.PUBLISHING),
    ],
)
def test_the_publication_status_is_derived_from_its_targets(
    statuses: list[TargetStatus], expected: PublicationStatus
) -> None:
    assert derive_publication_status(statuses) is expected


def test_a_publication_without_targets_cannot_be_derived() -> None:
    with pytest.raises(ValueError, match="at least one target"):
        derive_publication_status([])


def test_the_platform_catalogs_agree_across_layers() -> None:
    assert {platform.value for platform in Platform} == set(PUBLISHING_PLATFORMS)
    assert frozenset(Platform) == OAUTH_PLATFORMS | API_KEY_PLATFORMS
    assert not OAUTH_PLATFORMS & API_KEY_PLATFORMS
    assert frozenset(Platform) >= ARTICLE_PLATFORMS
    assert set(OAUTH_SCOPES) == OAUTH_PLATFORMS
    assert {platform for platform in Platform if platform.kind is ConnectionKind.OAUTH} == OAUTH_PLATFORMS
    assert {platform for platform in Platform if platform.content_kind is ContentKind.ARTICLE} == ARTICLE_PLATFORMS
    assert {key for key in PUBLISHING_CLIENT_GROUPS if key != "linkedin_pages"} == {
        platform.value for platform in OAUTH_PLATFORMS
    }


def test_every_platform_has_a_credit_cost_setting_and_a_flag_key() -> None:
    for platform in Platform:
        assert f"publishing.credits.{platform.value}" in SETTINGS
        assert platform.flag_key == f"publishing.{platform.value}"
    assert SETTINGS["publishing.credits.x"].default != 0
