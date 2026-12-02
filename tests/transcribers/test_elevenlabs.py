from transcription_bot.transcribers.replicate.elevenlabs import (
    Output,
    _format_output,
    _format_speaker,
)


def test_format_speaker_normalizes_model_ids():
    assert _format_speaker("speaker_0") == "SPEAKER_00"
    assert _format_speaker("speaker_12") == "SPEAKER_12"
    assert _format_speaker(None) == "UNKNOWN"


def test_format_output_groups_words_by_speaker():
    output = Output.model_validate(
        {
            "duration_seconds": 3.0,
            "text": "Hello there. General Kenobi.",
            "words": [
                {"text": "Hello", "start": 0.0, "end": 0.2, "speaker_id": "speaker_0"},
                {"text": " ", "start": 0.2, "end": 0.2, "speaker_id": "speaker_0"},
                {
                    "text": "there.",
                    "start": 0.2,
                    "end": 0.5,
                    "speaker_id": "speaker_0",
                },
                {
                    "text": "General",
                    "start": 1.0,
                    "end": 1.2,
                    "speaker_id": "speaker_1",
                },
                {"text": " ", "start": 1.2, "end": 1.2, "speaker_id": "speaker_1"},
                {
                    "text": "Kenobi.",
                    "start": 1.2,
                    "end": 1.5,
                    "speaker_id": "speaker_1",
                },
            ],
        }
    )

    assert _format_output(output) == (
        "SPEAKER_00: Hello there.\n\nSPEAKER_01: General Kenobi."
    )


def test_format_output_skips_audio_events_and_falls_back_to_text():
    output = Output.model_validate(
        {
            "duration_seconds": 1.0,
            "text": "Hello.",
            "words": [
                {"text": "Hello.", "start": 0.0, "end": 0.5, "speaker_id": "speaker_0"},
                {
                    "text": "[laughter]",
                    "start": 0.5,
                    "end": 0.6,
                    "speaker_id": "speaker_0",
                    "type": "audio_event",
                },
            ],
        }
    )
    assert _format_output(output) == "SPEAKER_00: Hello."

    no_words = Output.model_validate(
        {"duration_seconds": 1.0, "text": "Fallback.", "words": None}
    )
    assert _format_output(no_words) == "Fallback."
