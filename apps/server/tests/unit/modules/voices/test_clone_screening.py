import pytest
from tests.unit.modules.voices.support import CONTEXT, USER, Harness, build_harness, submitted

from motionile.core.errors import ServiceUnavailableError, ValidationAppError
from motionile.engine.safety import SubjectType
from motionile.modules.voices.runner import ScreeningOutageError


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch) -> Harness:
    return build_harness(monkeypatch)


async def test_consent_recordings_and_samples_are_screened_before_processing(harness: Harness) -> None:
    await harness.prepared_attempt(samples=2)

    assert [subject for _, subject, _ in harness.screen.audio] == [
        SubjectType.CONSENT_RECORDING,
        SubjectType.VOICE_SAMPLE,
        SubjectType.VOICE_SAMPLE,
    ]
    assert {user_id for user_id, _, _ in harness.screen.audio} == {USER}
    assert len(harness.processor.received) == 3


async def test_a_refused_sample_is_never_processed_or_stored(harness: Harness) -> None:
    started = await harness.clone.start(USER, harness.runtime.version, CONTEXT)
    harness.screen.audio_error = ValidationAppError(code="upload_malware_detected")

    with pytest.raises(ValidationAppError) as raised:
        await harness.clone.add_sample(USER, started.attempt_id, b"infected")

    assert raised.value.code == "upload_malware_detected"
    assert harness.processor.received == []
    assert harness.storage.objects == {}


async def test_a_refused_consent_recording_is_never_processed(harness: Harness) -> None:
    started = await harness.clone.start(USER, harness.runtime.version, CONTEXT)
    harness.screen.audio_error = ValidationAppError(code="upload_malware_detected")

    with pytest.raises(ValidationAppError):
        await harness.clone.replace_consent_recording(USER, started.attempt_id, b"infected")

    assert harness.processor.received == []


async def test_the_consent_transcript_is_moderated_before_cloning(harness: Harness) -> None:
    voice_id, _ = await submitted(harness)

    await harness.runner.run(voice_id, None)

    [(user_id, subject, text)] = harness.screen.transcripts
    assert (user_id, subject) == (USER, SubjectType.CONSENT_RECORDING)
    assert text == harness.transcriber.fixed_text
    assert harness.world.voices[voice_id].status == "ready"


async def test_a_refused_transcript_fails_the_voice_without_cloning(harness: Harness) -> None:
    voice_id, _ = await submitted(harness)
    harness.screen.transcript_error = ValidationAppError(code="content_blocked")

    await harness.runner.run(voice_id, None)

    voice = harness.world.voices[voice_id]
    assert (voice.status, voice.failure_code) == ("failed", "content_refused")
    assert harness.provider.clone_calls == []
    assert harness.world.consents == []


async def test_a_screening_outage_is_retried_instead_of_failing_the_voice(harness: Harness) -> None:
    voice_id, _ = await submitted(harness)
    harness.screen.transcript_error = ServiceUnavailableError(code="safety_unavailable")

    with pytest.raises(ScreeningOutageError):
        await harness.runner.run(voice_id, None)

    assert harness.world.voices[voice_id].status == "pending"
    assert harness.provider.clone_calls == []
