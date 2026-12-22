import logging
import tempfile
import time
from functools import partial
from pathlib import Path
from typing import cast

from telethon import Button
from telethon.events import StopPropagation
lazy from telethon.custom import Message

from transcription_bot.file_api.replicate_api import FileApi
from transcription_bot.handlers.summary import generate_summary
from transcription_bot.handlers.types import TranscriptionFailedError
from transcription_bot.handlers.utils import (
    notify_error,
)
from transcription_bot.settings import Settings
from transcription_bot.transcribers.replicate.elevenlabs import (
    ScribeParamsWithoutUrl,
    ScribeTranscriber,
)
from transcription_bot.transcribers.replicate.thomasmol import (
    ThomasmolParamsWithoutUrl,
    ThomasmolTranscriber,
)
from transcription_bot.utils.format_hhmmss import format_hhmmss
lazy from transcription_bot.transcribers.base import BaseTranscriber

from .download import DownloadHandler
from .utils import notify_me, on_update

_logger = logging.getLogger(__name__)

_MAX_TRANSCRIPTION_ATTEMPTS = 3


async def _log_progress(
    progress: str, reply_msg: Message, limit_lines: int = 3
) -> None:
    text = progress.splitlines()[-limit_lines:]
    progress_msg = f"Processing...\n<pre>{text}</pre>"
    await on_update(reply_msg, progress_msg)


async def _get_transcript(
    transcriber: BaseTranscriber,
    reply_msg: Message,
    url: str,
) -> str:
    """
    Transcribe and diarize an audio file that was uploaded to file storage.

    A failed prediction is retried, up to `_MAX_TRANSCRIPTION_ATTEMPTS` total
    attempts, before giving up.

    Returns the transcript.

    Raises `StopPropagation` if job result is `canceled`.
    """
    for attempt in range(1, _MAX_TRANSCRIPTION_ATTEMPTS + 1):
        pred_id = await transcriber.send_job(
            url,
            log_cb=partial(_log_progress, reply_msg=reply_msg),
        )
        cancel_msg = cast(
            "Message",
            await reply_msg.reply(
                "Transcribing...", buttons=[Button.inline("Cancel", pred_id)]
            ),
        )
        try:
            result, status = await transcriber.get_result()
        finally:
            await cancel_msg.delete()

        if result:
            return result

        if status == "canceled":
            await reply_msg.edit("Cancelled transcription.")
            raise StopPropagation

        error = transcriber.prediction_error
        if attempt < _MAX_TRANSCRIPTION_ATTEMPTS:
            _logger.warning(
                "Transcription attempt %s/%s failed: status=%s, error=%s. Retrying.",
                attempt,
                _MAX_TRANSCRIPTION_ATTEMPTS,
                status,
                error,
            )
            await on_update(
                reply_msg,
                f"Transcription attempt {attempt}/{_MAX_TRANSCRIPTION_ATTEMPTS} "
                f"failed ({status}). Retrying...",
            )
            continue

        msg = f"status={status!r}, error={error!r}"
        raise TranscriptionFailedError(msg)

    msg = "Transcription failed without a result"
    raise TranscriptionFailedError(msg)


def _prepare_transcriber(duration_s: float) -> BaseTranscriber:
    """Pick a transcriber that can handle the file's duration."""
    if duration_s > Settings.LONG_AUDIO_THRESHOLD_S:
        return ScribeTranscriber(
            Settings.SCRIBE_MODEL_VERSION,
            ScribeParamsWithoutUrl(),
        )

    return ThomasmolTranscriber(
        Settings.MODEL_VERSION,
        ThomasmolParamsWithoutUrl(),
    )


async def _download(
    message: Message, reply_msg: Message, api: FileApi
) -> tuple[str, str, float]:
    """
    Download the file attached to the message.

    Returns tuple of [URL of the uploaded file, Path.stem of the downloaded file,
    duration in seconds].
    """
    try:
        handler = DownloadHandler(message, reply_msg, api)
        url, filename, duration_s = await handler.download()

    except Exception as e:
        # The upload may have succeeded before a later step failed.
        await api.cleanup()
        await notify_error(message, "Encountered error:", e)
        raise StopPropagation from e
    return url, filename, duration_s


async def main_handler(message: Message) -> None:
    """Handle all incoming messages, including /start and audio/video files."""
    if not DownloadHandler.should_handle_message(message):
        reply_msg = cast(
            "Message",
            await message.reply(
                "Send me any audio/video file or voice message, and I will transcribe the audio from it for you. Transcribe time is approx 10x realtime.",
                silent=True,
            ),
        )
        raise StopPropagation

    reply_msg = cast("Message", await message.reply("Processing...", silent=True))

    api = FileApi()
    url, filename, duration_s = await _download(message, reply_msg, api)
    _logger.info("Filename from user: %s", filename)

    transcriber = _prepare_transcriber(duration_s)
    if duration_s > Settings.LONG_AUDIO_THRESHOLD_S:
        _logger.info("Using long-audio transcriber for %ss of audio", round(duration_s))

    # Generate transcript
    start = time.time()
    try:
        transcript = await _get_transcript(
            transcriber,
            reply_msg,
            url,
        )
    except StopPropagation:
        raise
    except Exception as e:
        await notify_error(message, "Transcription failed", e)
        raise StopPropagation from e
    finally:
        # The audio is only needed while the prediction runs.
        await api.cleanup()

    done_txt = f"Transcription done in {format_hhmmss(time.time() - start)}. Sending transcript..."
    await reply_msg.edit(done_txt)

    # Send transcript
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
        f = Path(temp_dir) / f"{filename}.txt"
        f.write_text(transcript)
        await message.reply(file=f)

        # Notify me
        log_msg = f"Completed transcription: {done_txt}"
        await notify_me(message, log_msg, f)

    # Generate minutes
    gen_minutes_msg = cast("Message", await message.reply("Generating minutes..."))
    minutes = await generate_summary(transcript)
    if not minutes:
        await notify_error(message, "Failed to generate minutes!")
        raise StopPropagation

    # Send minutes
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
        f = Path(temp_dir) / f"{filename}_minutes.txt"
        f.write_text(minutes)
        await gen_minutes_msg.delete()
        await message.reply(file=f)
        await notify_me(message, "Completed summary.", f)
