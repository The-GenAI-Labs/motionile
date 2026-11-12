import hashlib

from tests.unit.engine.audio.support import InMemorySynthesisCache, RecordingUsage

from motionile.engine.audio.cache_key import tts_cache_key
from motionile.engine.audio.models import SynthesisOptions, VoiceRef
from motionile.engine.audio.providers.fake import FakePronunciationDictionaries, FakeTTSProvider
from motionile.engine.audio.synthesis import CachedSynthesizer, speech_route
from motionile.engine.brand import Pronunciation
from motionile.engine.brand.pronunciation import DictionaryLocator, PronunciationPlan

OPTIONS = SynthesisOptions(language="en", output_format="wav")
VOICE = VoiceRef("fake", "fake-voice-aria", "en")
TEXT = "Try Motionile today"
ENTRY = Pronunciation(term="Motionile", spoken_as="Mo shun ile")
PLAN = PronunciationPlan(entries=[ENTRY])


def build(provider: FakeTTSProvider | None = None) -> tuple[CachedSynthesizer, FakeTTSProvider, RecordingUsage]:
    tts = provider or FakeTTSProvider()
    usage = RecordingUsage()
    return CachedSynthesizer(tts, InMemorySynthesisCache(), usage), tts, usage


async def test_without_pronunciations_the_cache_key_is_unchanged() -> None:
    synthesizer, _, _ = build()
    result = await synthesizer.synthesize(TEXT, VOICE, OPTIONS)
    assert result.cache_key == tts_cache_key("fake", "fake-tts-1", "fake-voice-aria", TEXT, OPTIONS)
    unmatched = PronunciationPlan(entries=[Pronunciation(term="Zed", spoken_as="Zee")])
    again = await synthesizer.synthesize(TEXT, VOICE, OPTIONS, unmatched)
    assert again.cache_key == result.cache_key
    assert again.cache_hit


async def test_substitution_speaks_the_respelling_and_keeps_the_original_words() -> None:
    synthesizer, provider, usage = build()
    result = await synthesizer.synthesize(TEXT, VOICE, OPTIONS, PLAN)
    assert provider.calls[-1][0] == "Try Mo shun ile today"
    assert [word.text for word in result.words] == ["Try", "Motionile", "today"]
    assert result.words[1].end_ms > result.words[1].start_ms
    assert result.words[2].start_ms >= result.words[1].end_ms
    assert result.characters == len("Try Mo shun ile today")
    assert len(usage.records) == 1


async def test_the_pronunciation_fingerprint_is_part_of_the_cache_key() -> None:
    synthesizer, provider, _ = build()
    plain = await synthesizer.synthesize(TEXT, VOICE, OPTIONS)
    respelled = await synthesizer.synthesize(TEXT, VOICE, OPTIONS, PLAN)
    edited = await synthesizer.synthesize(
        TEXT, VOICE, OPTIONS, PronunciationPlan(entries=[Pronunciation(term="Motionile", spoken_as="Motion isle")])
    )
    spoken_hash = hashlib.sha256(b"Try Mo shun ile today").hexdigest()
    assert respelled.cache_key == tts_cache_key(
        "fake", "fake-tts-1", "fake-voice-aria", TEXT, OPTIONS, f"substitution:{spoken_hash}"
    )
    assert len({plain.cache_key, respelled.cache_key, edited.cache_key}) == 3
    assert not edited.cache_hit
    repeat = await synthesizer.synthesize(TEXT, VOICE, OPTIONS, PLAN)
    assert repeat.cache_hit
    assert len(provider.calls) == 3


async def test_a_matching_dictionary_is_sent_to_a_provider_that_supports_it() -> None:
    dictionaries = FakePronunciationDictionaries()
    version = await dictionaries.create("brand", dictionaries.rules_for([ENTRY], "fake-tts-1").rules)
    locator = DictionaryLocator.model_validate(
        {
            "provider": "elevenlabs",
            "model": "fake-tts-1",
            "dictionary_id": version.dictionary_id,
            "version_id": version.version_id,
        }
    )
    provider = FakeTTSProvider(dictionaries=dictionaries)
    provider.name = "elevenlabs"
    synthesizer, _, _ = build(provider)
    plan = PronunciationPlan(entries=[ENTRY], dictionary=locator)
    result = await synthesizer.synthesize(TEXT, VOICE, OPTIONS, plan)
    assert provider.locators == [locator]
    assert provider.calls[-1][0] == TEXT
    assert [word.text for word in result.words] == ["Try", "Motionile", "today"]
    assert result.cache_key == tts_cache_key(
        "elevenlabs", "fake-tts-1", "fake-voice-aria", TEXT, OPTIONS, locator.fingerprint
    )


def test_a_dictionary_for_another_provider_or_model_falls_back_to_substitution() -> None:
    locator = DictionaryLocator(model="eleven_v3", dictionary_id="d1", version_id="v1")
    route = speech_route(FakeTTSProvider(), TEXT, PronunciationPlan(entries=[ENTRY], dictionary=locator))
    assert route.locator is None
    assert route.substituted is not None
    assert route.text == "Try Mo shun ile today"


def test_a_dictionary_is_skipped_when_no_term_occurs() -> None:
    provider = FakeTTSProvider()
    provider.name = "elevenlabs"
    locator = DictionaryLocator(model="fake-tts-1", dictionary_id="d1", version_id="v1")
    route = speech_route(provider, "Nothing to change", PronunciationPlan(entries=[ENTRY], dictionary=locator))
    assert route.fingerprint is None
    assert route.locator is None
