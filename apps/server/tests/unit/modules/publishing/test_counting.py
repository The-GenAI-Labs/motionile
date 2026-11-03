import time

import pytest

from motionile.modules.publishing import CountingMethod
from motionile.modules.publishing.counting import (
    X_MAX_WEIGHTED_LENGTH,
    X_URL_LENGTH,
    count_graphemes,
    count_text,
    count_x_weighted,
    exceeds,
    find_urls,
    iter_graphemes,
)

FAMILY = "\U0001f468\u200d\U0001f469\u200d\U0001f467"
THUMBS_UP_DARK = "\U0001f44d\U0001f3ff"
INDIA = "\U0001f1ee\U0001f1f3"
KEYCAP_ONE = "1\ufe0f\u20e3"
RAINBOW_FLAG = "\U0001f3f3\ufe0f\u200d\U0001f308"
GRINNING = "\U0001f600"
E_ACUTE_DECOMPOSED = "e\u0301"
E_ACUTE = "\u00e9"
HANGUL_SYLLABLE = "\ud55c"
HANGUL_JAMO = "\u1112\u1161\u11ab"
DEVANAGARI_KI = "\u0915\u093f"
THAI_AM = "\u0e01\u0e33"
TAG_FLAG_ENGLAND = "\U0001f3f4\U000e0067\U000e0062\U000e0065\U000e006e\U000e0067\U000e007f"


@pytest.mark.unit
@pytest.mark.parametrize(
    ("text", "characters", "utf16", "graphemes", "bytes_"),
    [
        ("", 0, 0, 0, 0),
        ("hello", 5, 5, 5, 5),
        (E_ACUTE, 1, 1, 1, 2),
        (E_ACUTE_DECOMPOSED, 2, 2, 1, 3),
        (GRINNING, 1, 2, 1, 4),
        (FAMILY, 5, 8, 1, 18),
        (THUMBS_UP_DARK, 2, 4, 1, 8),
        (INDIA, 2, 4, 1, 8),
        (KEYCAP_ONE, 3, 3, 1, 7),
        (RAINBOW_FLAG, 4, 6, 1, 14),
        (TAG_FLAG_ENGLAND, 7, 14, 1, 28),
        ("\u4f60\u597d", 2, 2, 2, 6),
        (HANGUL_JAMO, 3, 3, 1, 9),
        (HANGUL_SYLLABLE, 1, 1, 1, 3),
        (DEVANAGARI_KI, 2, 2, 1, 6),
        (THAI_AM, 2, 2, 1, 6),
        ("a\r\nb", 4, 4, 3, 4),
        ("a\n\nb", 4, 4, 4, 4),
    ],
)
def test_every_method_counts_its_own_unit(text: str, characters: int, utf16: int, graphemes: int, bytes_: int) -> None:
    assert count_text(CountingMethod.CHARACTERS, text) == characters
    assert count_text(CountingMethod.UTF16, text) == utf16
    assert count_text(CountingMethod.GRAPHEMES, text) == graphemes
    assert count_text(CountingMethod.BYTES, text) == bytes_


@pytest.mark.unit
def test_lone_surrogates_do_not_raise() -> None:
    lone = "a\ud800b"

    assert count_text(CountingMethod.UTF16, lone) == 3
    assert count_text(CountingMethod.BYTES, lone) == 5
    assert count_text(CountingMethod.GRAPHEMES, lone) == 3


@pytest.mark.unit
def test_bytes_method_matches_youtube_description_limit() -> None:
    assert not exceeds(CountingMethod.BYTES, "a" * 5000, 5000)
    assert exceeds(CountingMethod.BYTES, "a" * 4999 + E_ACUTE, 5000)
    assert not exceeds(CountingMethod.CHARACTERS, "a" * 4999 + E_ACUTE, 5000)


@pytest.mark.unit
def test_tiktok_style_utf16_limit_counts_astral_characters_twice() -> None:
    assert not exceeds(CountingMethod.UTF16, GRINNING * 1100, 2200)
    assert exceeds(CountingMethod.UTF16, GRINNING * 1101, 2200)


@pytest.mark.unit
def test_exceeds_is_strictly_greater_than_the_limit() -> None:
    assert not exceeds(CountingMethod.CHARACTERS, "abc", 3)
    assert exceeds(CountingMethod.CHARACTERS, "abcd", 3)
    assert not exceeds(CountingMethod.X_WEIGHTED, "a" * 280, X_MAX_WEIGHTED_LENGTH)
    assert exceeds(CountingMethod.X_WEIGHTED, "a" * 281, X_MAX_WEIGHTED_LENGTH)


@pytest.mark.unit
def test_grapheme_segmentation_splits_adjacent_clusters() -> None:
    assert list(iter_graphemes(f"a{FAMILY}b")) == ["a", FAMILY, "b"]
    assert list(iter_graphemes(INDIA * 2)) == [INDIA, INDIA]
    assert list(iter_graphemes(INDIA + "\U0001f1fa")) == [INDIA, "\U0001f1fa"]
    assert list(iter_graphemes(GRINNING * 2)) == [GRINNING, GRINNING]
    assert list(iter_graphemes("")) == []


@pytest.mark.unit
def test_zero_width_joiner_without_pictographic_neighbours_does_not_join() -> None:
    assert count_graphemes("a\u200db") == 2
    assert count_graphemes(f"{GRINNING}\u200da") == 2
    assert count_graphemes(f"{GRINNING}\u200d{GRINNING}") == 1


@pytest.mark.unit
def test_combining_marks_stack_on_their_base() -> None:
    assert count_graphemes("a\u0301\u0302\u0303") == 1
    assert count_graphemes("\u0301a") == 2


@pytest.mark.unit
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", 0),
        ("hello", 5),
        ("a" * 280, 280),
        ("\u4f60\u597d", 4),
        ("\u0416\u0443\u043a", 3),
        ("caf\u00e9", 4),
        (E_ACUTE_DECOMPOSED, 1),
        ("\u2014", 1),
        ("\u10ff", 1),
        ("\u2019", 1),
        ("\u2013", 1),
        ("\u2032", 1),
        ("\u2038", 2),
        ("\u200d", 1),
        ("\u200e", 2),
        ("\u1100", 2),
        ("\u1101", 2),
        ("\u1200", 2),
        ("\uff21", 2),
        ("\u3042\u3044", 4),
        ("\ud55c\uae00", 4),
        (GRINNING, 2),
        (GRINNING * 3, 6),
        (FAMILY, 2),
        (THUMBS_UP_DARK, 2),
        (INDIA, 2),
        (KEYCAP_ONE, 2),
        (RAINBOW_FLAG, 2),
        (TAG_FLAG_ENGLAND, 2),
        ("\u00a9", 1),
        ("\u00a9\ufe0f", 2),
        ("\u2764\ufe0f", 2),
        ("\u2764", 2),
        ("a" + GRINNING + "b", 4),
        ("\n", 1),
        ("a\u0301\u0302", 2),
    ],
)
def test_x_weighted_counts_code_points_by_range_and_emoji_as_two(text: str, expected: int) -> None:
    assert count_x_weighted(text) == expected


@pytest.mark.unit
def test_x_weighted_normalizes_to_nfc_before_counting() -> None:
    assert count_x_weighted(E_ACUTE_DECOMPOSED * 3) == count_x_weighted(E_ACUTE * 3) == 3


@pytest.mark.unit
def test_x_weighted_limit_for_cjk_is_half_the_characters() -> None:
    assert not exceeds(CountingMethod.X_WEIGHTED, "\u4f60" * 140, X_MAX_WEIGHTED_LENGTH)
    assert exceeds(CountingMethod.X_WEIGHTED, "\u4f60" * 141, X_MAX_WEIGHTED_LENGTH)


@pytest.mark.unit
@pytest.mark.parametrize(
    "url",
    [
        "https://example.com",
        "http://example.com/",
        "HTTPS://EXAMPLE.COM/Path",
        "https://sub.domain.example.co.uk/a/b?c=d&e=f#frag",
        "https://example.com:8080/x",
        "https://example.com/" + "a" * 200,
        "example.com",
        "www.example.com",
        "example.com/path",
        "example.io",
        "example.dev/docs",
        "example.co/path",
        "example.tv/watch",
        "readme.md",
        "https://example.technology/x",
        "https://b\u00fccher.example.com/",
        "b\u00fccher.de",
        "https://example.com/wiki/Foo_(bar)",
        "https://example.xn--p1ai",
    ],
)
def test_every_url_counts_the_fixed_length(url: str) -> None:
    assert count_x_weighted(url) == X_URL_LENGTH
    assert count_x_weighted(f"look {url} now") == X_URL_LENGTH + len("look  now")


@pytest.mark.unit
@pytest.mark.parametrize(
    "text",
    [
        "example.co",
        "example.tv",
        "e.g",
        "i.e. this",
        "Dr.Smith",
        "foo.notatld",
        "user@example.com",
        "@example.com",
        "#example.com",
        "$example.com",
        "version 1.2",
        "3.14",
        "http://",
        "hello.",
        "...",
    ],
)
def test_text_that_is_not_a_url_is_counted_by_characters(text: str) -> None:
    assert find_urls(text) == []
    assert count_x_weighted(text) == len(text)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("text", "url"),
    [
        ("see https://example.com.", "https://example.com"),
        ("see https://example.com, ok", "https://example.com"),
        ("(https://example.com)", "https://example.com"),
        ("(see https://example.com/a)", "https://example.com/a"),
        ("https://example.com/a?", "https://example.com/a"),
        ("https://example.com/a!", "https://example.com/a"),
        ('"https://example.com/a"', "https://example.com/a"),
        ("https://example.com/a;", "https://example.com/a"),
        ("https://example.com/wiki/Foo_(bar)", "https://example.com/wiki/Foo_(bar)"),
        ("(https://example.com/wiki/Foo_(bar))", "https://example.com/wiki/Foo_(bar)"),
        ("https://example.com/a?b=c&d=e", "https://example.com/a?b=c&d=e"),
        ("https://example.com/a#top", "https://example.com/a#top"),
        ("\u3053\u308c\u306fhttps://example.com\u3002", "https://example.com"),
        ("example.com/path.", "example.com/path"),
        ("https://example.com:123456/x", "https://example.com"),
    ],
)
def test_adjacent_punctuation_is_not_part_of_the_url(text: str, url: str) -> None:
    spans = find_urls(text)

    assert [text[start:end] for start, end in spans] == [url]


@pytest.mark.unit
def test_trailing_punctuation_stays_counted_as_text() -> None:
    assert count_x_weighted("see https://example.com.") == len("see ") + X_URL_LENGTH + 1
    assert count_x_weighted("(https://example.com/a)") == 2 + X_URL_LENGTH


@pytest.mark.unit
def test_multiple_urls_each_count_the_fixed_length() -> None:
    text = "https://example.com/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa and example.org plus https://x.co/y"

    assert count_x_weighted(text) == 3 * X_URL_LENGTH + len(" and ") + len(" plus ")


@pytest.mark.unit
def test_short_urls_still_count_the_fixed_length() -> None:
    assert count_x_weighted("a.io") == X_URL_LENGTH


@pytest.mark.unit
def test_urls_next_to_emoji_and_cjk_are_detected_once() -> None:
    assert count_x_weighted(f"{GRINNING}https://example.com{GRINNING}") == 2 + X_URL_LENGTH + 2
    assert count_x_weighted("\u4f60\u597d example.com \u4f60\u597d") == 4 + 1 + X_URL_LENGTH + 1 + 4


@pytest.mark.unit
def test_post_with_long_url_fits_when_text_plus_fixed_length_is_within_limit() -> None:
    long_url = "https://example.com/" + "p" * 400
    text = "a" * (X_MAX_WEIGHTED_LENGTH - X_URL_LENGTH - 1) + " " + long_url

    assert count_x_weighted(text) == X_MAX_WEIGHTED_LENGTH
    assert not exceeds(CountingMethod.X_WEIGHTED, text, X_MAX_WEIGHTED_LENGTH)
    assert exceeds(CountingMethod.X_WEIGHTED, "a" + text, X_MAX_WEIGHTED_LENGTH)


@pytest.mark.unit
def test_hashtags_and_mentions_count_as_plain_text() -> None:
    assert count_x_weighted("#motionile @someone") == len("#motionile @someone")


ADVERSARIAL_UNITS = {
    "dotted_letters": "a.",
    "accented_letters": "\u00e9",
    "dotted_digits": "a.1",
    "hyphenated_letters": "\u00e9-",
    "wide_labels": "\u0663" * 62 + ".",
}
ADVERSARIAL_CHARS = 20_000
TIME_BUDGET_SECONDS = 5.0


@pytest.mark.unit
@pytest.mark.parametrize("case", ADVERSARIAL_UNITS)
def test_hostile_host_shapes_are_scanned_in_bounded_time(case: str) -> None:
    unit = ADVERSARIAL_UNITS[case]
    text = unit * (ADVERSARIAL_CHARS // len(unit))

    started = time.process_time()
    find_urls(text)
    count_x_weighted(text)

    assert time.process_time() - started < TIME_BUDGET_SECONDS


@pytest.mark.unit
def test_a_host_label_may_have_sixty_three_characters_and_no_more() -> None:
    assert find_urls(f"{'a' * 63}.com/x") == [(0, 63 + len(".com/x"))]
    assert find_urls(f"{'a' * 64}.com/x") == []


@pytest.mark.unit
def test_a_host_may_have_sixteen_labels_and_no_more() -> None:
    sixteen = ".".join(["a"] * 15 + ["example.com/x"])
    seventeen = ".".join(["a"] * 16 + ["example.com/x"])

    assert find_urls(sixteen) == [(0, len(sixteen))]
    assert find_urls(seventeen) == [(2, len(seventeen))]
