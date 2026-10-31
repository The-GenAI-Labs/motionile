import math

import pytest

from motionile.engine.ai.memory import Disposition, cosine_similarity, disposition_of, normalized_text, threshold_of


def test_identical_vectors_have_similarity_one() -> None:
    assert cosine_similarity([1.0, 2.0, 3.0], [1.0, 2.0, 3.0]) == pytest.approx(1.0)


def test_orthogonal_vectors_have_similarity_zero() -> None:
    assert cosine_similarity([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)


def test_opposite_vectors_have_similarity_minus_one() -> None:
    assert cosine_similarity([1.0, 1.0], [-1.0, -1.0]) == pytest.approx(-1.0)


def test_scale_does_not_change_similarity() -> None:
    assert cosine_similarity([1.0, 2.0], [10.0, 20.0]) == pytest.approx(1.0)


def test_a_zero_vector_has_similarity_zero() -> None:
    assert cosine_similarity([0.0, 0.0], [1.0, 1.0]) == 0.0


def test_known_angle() -> None:
    assert cosine_similarity([1.0, 0.0], [1.0, 1.0]) == pytest.approx(math.sqrt(0.5))


def test_mismatched_dimensions_are_rejected() -> None:
    with pytest.raises(ValueError, match="dimensions"):
        cosine_similarity([1.0], [1.0, 2.0])


def test_the_threshold_is_given_in_thousandths() -> None:
    assert threshold_of(920) == pytest.approx(0.92)


@pytest.mark.parametrize(
    ("live", "rejected", "expected"),
    [
        (None, None, Disposition.NEW),
        (0.5, 0.5, Disposition.NEW),
        (0.92, None, Disposition.MERGED),
        (0.95, 0.1, Disposition.MERGED),
        (None, 0.92, Disposition.SUPPRESSED),
        (0.99, 0.93, Disposition.SUPPRESSED),
        (0.919, 0.919, Disposition.NEW),
    ],
)
def test_disposition_follows_the_threshold(live: float | None, rejected: float | None, expected: Disposition) -> None:
    assert disposition_of(live, rejected, 0.92) is expected


def test_normalized_text_ignores_case_and_spacing() -> None:
    assert normalized_text("  Prefers   SHORT\tvideos \n") == "prefers short videos"
