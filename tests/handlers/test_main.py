from transcription_bot.handlers.main import _prepare_transcriber
from transcription_bot.transcribers.replicate.elevenlabs import ScribeTranscriber
from transcription_bot.transcribers.replicate.thomasmol import ThomasmolTranscriber


def test_prepare_transcriber_uses_whisper_for_short_audio():
    assert isinstance(_prepare_transcriber(3600), ThomasmolTranscriber)


def test_prepare_transcriber_uses_scribe_for_long_audio():
    assert isinstance(_prepare_transcriber(3601), ScribeTranscriber)
