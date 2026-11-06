import httpx
import pytest
from tests.unit.engine.audio.support import json_response
from tests.unit.engine.audio.test_elevenlabs import OPTIONS, VOICE, alignment_for, build, speech_payload

from motionile.engine.audio.providers.base import ProviderRejectedError
from motionile.engine.audio.providers.elevenlabs import (
    ElevenLabsPronunciationDictionaries,
    ElevenLabsTTS,
    rule_set_for,
)
from motionile.engine.brand import Pronunciation
from motionile.engine.brand.pronunciation import DictionaryLocator

ENTRIES = [
    Pronunciation(term="SQL", spoken_as="sequel", case_sensitive=False),
    Pronunciation(term="Nguyen", ipa="ŋwiən"),
    Pronunciation(term="Motionile AI", spoken_as="Mo shun ile A I", ipa="moʊʃənəl"),
]
LOCATOR = DictionaryLocator(model="eleven_multilingual_v2", dictionary_id="dict_1", version_id="ver_2")


def dictionary_response(version: str = "ver_1", count: int = 2) -> httpx.Response:
    return json_response({"id": "dict_1", "version_id": version, "version_rules_num": count, "name": "x"})


def test_multilingual_v2_gets_alias_rules_only_longest_first() -> None:
    rule_set = rule_set_for(ENTRIES, "eleven_multilingual_v2")
    assert [(rule.term, rule.kind, rule.replacement) for rule in rule_set.rules] == [
        ("Motionile AI", "alias", "Mo shun ile A I"),
        ("SQL", "alias", "sequel"),
    ]
    assert rule_set.skipped == (1,)
    assert rule_set.rules[1].case_sensitive is False


def test_phoneme_models_get_ipa_rules() -> None:
    rule_set = rule_set_for(ENTRIES, "eleven_v3")
    assert [(rule.term, rule.kind) for rule in rule_set.rules] == [
        ("Motionile AI", "phoneme"),
        ("Nguyen", "phoneme"),
        ("SQL", "alias"),
    ]
    assert rule_set.skipped == ()


async def test_create_posts_named_rules_in_the_documented_shape() -> None:
    api, script, _, _ = build(dictionary_response())
    rules = rule_set_for(ENTRIES, "eleven_v3").rules
    version = await ElevenLabsPronunciationDictionaries(api).create("motionile-brand-1", rules)
    assert script.last.url.path == "/v1/pronunciation-dictionaries/add-from-rules"
    body = script.last_json
    assert body["name"] == "motionile-brand-1"
    assert body["rules"] == [
        {
            "string_to_replace": "Motionile AI",
            "type": "phoneme",
            "phoneme": "moʊʃənəl",
            "alphabet": "ipa",
            "case_sensitive": True,
            "word_boundaries": True,
        },
        {
            "string_to_replace": "Nguyen",
            "type": "phoneme",
            "phoneme": "ŋwiən",
            "alphabet": "ipa",
            "case_sensitive": True,
            "word_boundaries": True,
        },
        {
            "string_to_replace": "SQL",
            "type": "alias",
            "alias": "sequel",
            "case_sensitive": False,
            "word_boundaries": True,
        },
    ]
    assert (version.dictionary_id, version.version_id, version.rules_count) == ("dict_1", "ver_1", 2)


async def test_replace_and_archive_use_the_dictionary_endpoints() -> None:
    api, script, _, _ = build(dictionary_response("ver_9"), json_response({"id": "dict_1"}))
    dictionaries = ElevenLabsPronunciationDictionaries(api)
    version = await dictionaries.replace_rules("dict_1", rule_set_for(ENTRIES, "eleven_multilingual_v2").rules)
    assert script.requests[0].url.path == "/v1/pronunciation-dictionaries/dict_1/set-rules"
    assert version.version_id == "ver_9"
    await dictionaries.archive("dict_1")
    assert script.last.method == "PATCH"
    assert script.last.url.path == "/v1/pronunciation-dictionaries/dict_1"
    assert script.last_json == {"archived": True}


async def test_a_malformed_dictionary_id_is_refused_before_any_request() -> None:
    api, script, _, _ = build()
    with pytest.raises(ProviderRejectedError):
        await ElevenLabsPronunciationDictionaries(api).archive("../voices")
    assert script.requests == []


async def test_synthesis_pins_the_locator_version() -> None:
    api, script, _, meter = build(json_response(speech_payload("Hello SQL world")))
    result = await ElevenLabsTTS(api, meter).synthesize_with_dictionary("Hello SQL world", VOICE, OPTIONS, LOCATOR)
    assert script.last_json["pronunciation_dictionary_locators"] == [
        {"pronunciation_dictionary_id": "dict_1", "version_id": "ver_2"}
    ]
    assert [word.text for word in result.words] == ["Hello", "SQL", "world"]


async def test_an_alignment_of_the_respelled_text_maps_back_to_the_original_words() -> None:
    payload = speech_payload("Hello sequel world") | {"alignment": alignment_for("Hello sequel world")}
    api, _, _, meter = build(json_response(payload))
    result = await ElevenLabsTTS(api, meter).synthesize_with_dictionary("Hello SQL world", VOICE, OPTIONS, LOCATOR)
    assert [word.text for word in result.words] == ["Hello", "SQL", "world"]
    assert result.words[1].start_ms >= result.words[0].end_ms


async def test_a_locator_for_another_model_is_refused() -> None:
    api, script, _, meter = build()
    other = LOCATOR.model_copy(update={"model": "eleven_v3"})
    with pytest.raises(ProviderRejectedError):
        await ElevenLabsTTS(api, meter).synthesize_with_dictionary("Hello", VOICE, OPTIONS, other)
    assert script.requests == []
