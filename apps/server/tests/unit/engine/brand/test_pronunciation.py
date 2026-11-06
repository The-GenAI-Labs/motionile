from collections.abc import Sequence

from motionile.engine.audio.models import WordTiming
from motionile.engine.brand import Pronunciation
from motionile.engine.brand.pronunciation import (
    DictionaryLocator,
    apply_substitutions,
    entries_sha256,
    matching_terms,
    remap_words,
)


def entry(term: str, spoken: str, *, case_sensitive: bool = True, whole_word: bool = True) -> Pronunciation:
    return Pronunciation(term=term, spoken_as=spoken, case_sensitive=case_sensitive, whole_word=whole_word)


def timed(words: Sequence[str], step: int = 100) -> list[WordTiming]:
    return [WordTiming(word, index * step, index * step + step - 10) for index, word in enumerate(words)]


def test_whole_words_are_replaced_case_sensitively_by_default() -> None:
    result = apply_substitutions(
        "Motionile makes motionile videos; Motionilely not.", [entry("Motionile", "Mo shun ile")]
    )
    assert result.spoken == "Mo shun ile makes motionile videos; Motionilely not."
    assert len(result.replacements) == 1


def test_case_insensitive_and_partial_word_entries() -> None:
    insensitive = apply_substitutions("SQL and sql", [entry("sql", "sequel", case_sensitive=False)])
    assert insensitive.spoken == "sequel and sequel"
    partial = apply_substitutions("GIFs", [entry("GIF", "jif", whole_word=False)])
    assert partial.spoken == "jifs"


def test_the_longest_term_wins_where_terms_overlap() -> None:
    entries = [entry("York", "Yawk"), entry("New York", "Noo Yawk")]
    assert apply_substitutions("New York and York", entries).spoken == "Noo Yawk and Yawk"


def test_devanagari_word_boundaries_respect_vowel_signs() -> None:
    entries = [entry("राम", "Raam")]
    assert apply_substitutions("राम आया", entries).spoken == "Raam आया"
    assert apply_substitutions("रामा आया", entries).spoken == "रामा आया"


def test_ipa_only_entries_are_not_substituted() -> None:
    result = apply_substitutions("Nguyen spoke", [Pronunciation(term="Nguyen", ipa="ŋwiən")])
    assert not result.changed
    assert result.fingerprint is None
    assert matching_terms("Nguyen spoke", [Pronunciation(term="Nguyen", ipa="ŋwiən")])


def test_timings_map_back_to_the_original_words() -> None:
    substituted = apply_substitutions("Try Motionile today", [entry("Motionile", "Mo shun ile")])
    spoken = timed(substituted.spoken.split())
    words = remap_words(substituted, spoken, 1000)
    assert [word.text for word in words] == ["Try", "Motionile", "today"]
    assert (words[1].start_ms, words[1].end_ms) == (spoken[1].start_ms, spoken[3].end_ms)
    assert (words[2].start_ms, words[2].end_ms) == (spoken[4].start_ms, spoken[4].end_ms)


def test_a_multi_word_term_shares_its_spoken_span() -> None:
    substituted = apply_substitutions("Visit New York now", [entry("New York", "Nyork")])
    spoken = timed(substituted.spoken.split())
    words = remap_words(substituted, spoken, 1000)
    assert [word.text for word in words] == ["Visit", "New", "York", "now"]
    assert words[1].start_ms == spoken[1].start_ms
    assert words[2].end_ms == spoken[1].end_ms
    assert words[1].end_ms == words[2].start_ms


def test_punctuation_glued_to_a_term_stays_with_it() -> None:
    substituted = apply_substitutions("Motionile's demo.", [entry("Motionile", "Mo shun")])
    assert substituted.spoken == "Mo shun's demo."
    words = remap_words(substituted, timed(substituted.spoken.split()), 1000)
    assert [word.text for word in words] == ["Motionile's", "demo."]
    assert words[0].end_ms == 190


def test_a_mismatched_word_count_falls_back_to_alignment() -> None:
    substituted = apply_substitutions("one two three", [entry("two", "too")])
    words = remap_words(substituted, timed(["one", "too"]), 1000)
    assert [word.text for word in words] == ["one", "two", "three"]


def test_fingerprints_follow_the_spoken_text() -> None:
    first = apply_substitutions("Hello Motionile", [entry("Motionile", "Mo shun ile")])
    second = apply_substitutions("Hello Motionile", [entry("Motionile", "Mo shun ile"), entry("Zed", "Zee")])
    third = apply_substitutions("Hello Motionile", [entry("Motionile", "Motion isle")])
    assert first.fingerprint == second.fingerprint
    assert first.fingerprint != third.fingerprint


def test_entry_hash_is_stable_and_sensitive_to_content() -> None:
    entries = [entry("A", "ay"), entry("Bee", "bee")]
    assert entries_sha256(entries) == entries_sha256(list(entries))
    assert entries_sha256(entries) != entries_sha256([entry("A", "ah"), entry("Bee", "bee")])


def test_dictionary_locators_fingerprint_their_version() -> None:
    locator = DictionaryLocator(model="eleven_multilingual_v2", dictionary_id="dict1", version_id="v2")
    assert locator.fingerprint == "dictionary:elevenlabs:dict1:v2"
