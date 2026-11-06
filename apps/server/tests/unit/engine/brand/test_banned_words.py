from motionile.engine.brand.banned_words import banned_by_field, contains_banned, find_banned

WORDS = ["cheap", "free trial", "Guaranteed"]


def test_matches_are_case_insensitive_and_whole_word() -> None:
    matches = find_banned("A CHEAP plan, not cheaper. GUARANTEED!", WORDS)
    assert [match.word for match in matches] == ["cheap", "Guaranteed"]


def test_phrases_match_across_collapsed_whitespace() -> None:
    assert contains_banned("Start your free\n  trial now", WORDS)


def test_zero_width_and_compatibility_tricks_do_not_hide_a_word() -> None:
    assert contains_banned("che\u200bap deals", WORDS)
    assert contains_banned("".join(chr(0xFF00 + ord(letter) - 0x20) for letter in "cheap") + " deals", WORDS)


def test_hashtags_count_as_word_boundaries() -> None:
    assert contains_banned("#cheap #deals", WORDS)


def test_findings_are_grouped_by_field() -> None:
    found = banned_by_field({"caption": "Cheap and cheap", "title": "Fine"}, WORDS)
    assert found == {"caption": ("cheap",)}


def test_an_empty_list_matches_nothing() -> None:
    assert find_banned("anything", []) == []
