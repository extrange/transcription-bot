import re
from typing import Any, Literal

from pydantic import BaseModel

from transcription_bot.transcribers.replicate.base import ReplicateTranscriberBase

# Scribe reports speakers as "speaker_0". The rest of the bot uses "SPEAKER_00".
_SPEAKER_PATTERN = re.compile(r"speaker_(\d+)", re.IGNORECASE)
_SENTENCE_END_PATTERN = re.compile(r"[.!?][\"')\]]*$")
_MAX_GAP_WITHIN_UTTERANCE_S = 1.5
_MAX_UTTERANCE_DURATION_S = 30


class Word(BaseModel):
    """A single token from ElevenLabs Scribe."""

    end: float
    speaker_id: str | None = None
    start: float
    text: str
    type: str = "word"


class Output(BaseModel):
    """Output from elevenlabs/scribe-v2."""

    duration_seconds: float
    language_code: str | None = None
    text: str
    words: list[Word] | None = None


class ScribeParamsWithoutUrl(BaseModel):
    """Parameters for elevenlabs/scribe-v2, without the audio URL."""

    diarize: bool = True
    """Tag each word with a speaker id."""

    language_code: str | None = "en"
    """Language code like 'en'. Leave empty to auto-detect."""

    timestamps_granularity: Literal["word", "character"] = "word"
    """Granularity of the timestamps returned by the model."""


class ScribeParams(ScribeParamsWithoutUrl):
    """Same as ScribeParamsWithoutUrl but with the audio URL."""

    audio: str


def _format_speaker(speaker_id: str | None) -> str:
    """Normalize the model's speaker ids to the bot's SPEAKER_00 format."""
    if not speaker_id:
        return "UNKNOWN"

    match = _SPEAKER_PATTERN.fullmatch(speaker_id)
    if match:
        return f"SPEAKER_{int(match.group(1)):02d}"

    return speaker_id.upper()


def _format_output(output: Output) -> str:
    """Group word-level output into speaker-labelled utterances."""
    if not output.words:
        return output.text

    utterances: list[tuple[str, str]] = []
    current_text: list[str] = []
    current_speaker = "UNKNOWN"
    utterance_start = 0.0
    utterance_end = 0.0

    def flush() -> None:
        text = re.sub(r"\s+", " ", "".join(current_text)).strip()
        if text:
            utterances.append((current_speaker, text))

    for word in output.words:
        if word.type == "audio_event" or not word.text:
            continue

        speaker = _format_speaker(word.speaker_id or current_speaker)
        last_token = next(
            (token for token in reversed(current_text) if token.strip()), ""
        )
        new_utterance = (
            speaker != current_speaker
            or (
                current_text
                and word.start - utterance_end > _MAX_GAP_WITHIN_UTTERANCE_S
                and bool(_SENTENCE_END_PATTERN.search(last_token))
            )
            or (current_text and word.end - utterance_start > _MAX_UTTERANCE_DURATION_S)
        )

        if new_utterance:
            flush()
            current_text = []
            current_speaker = speaker
            utterance_start = word.start
        elif not current_text:
            current_speaker = speaker
            utterance_start = word.start

        current_text.append(word.text)
        utterance_end = word.end

    flush()
    return "\n\n".join(f"{speaker}: {text}" for speaker, text in utterances)


class ScribeTranscriber(ReplicateTranscriberBase):
    """Uses elevenlabs/scribe-v2, which handles long audio files."""

    def __init__(self, version: str | None, params: ScribeParamsWithoutUrl) -> None:
        """Prepare a prediction pipeline."""
        self.params = params
        super().__init__(version)

    def _get_model_name(self) -> str:
        return "elevenlabs/scribe-v2"

    def _get_model_params(self, file_url: str) -> dict[str, Any]:
        params_with_url = ScribeParams(**self.params.model_dump(), audio=file_url)
        return params_with_url.model_dump(exclude_none=True)

    def _process_output(self, model_output: Any) -> str:
        output = Output.model_validate(model_output)
        return _format_output(output)
