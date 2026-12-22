import asyncio
import json
import logging
import shutil
import subprocess
import traceback
from typing import cast
lazy from pathlib import Path

from telethon import TelegramClient, errors
lazy from telethon.custom import Message
lazy from telethon.types import User

from transcription_bot.handlers.types import ReencodeError
from transcription_bot.settings import Settings

_logger = logging.getLogger(__name__)

# Opus is transparent enough for speech at 32 kbps and Whisper only looks at
# frequencies up to 16 kHz anyway. Re-encode at a lower rate only when needed.
MAX_AUDIO_BITRATE_KBPS = 32
MIN_AUDIO_BITRATE_KBPS = 8


async def on_update(message: Message, text: str, parse_mode: str = "html") -> None:
    """Update a telegram message with the text. Use as a callback."""
    # Don't update the message if it is identical or Telegram will throw errors
    try:
        await message.edit(text, parse_mode=parse_mode)
    except errors.FloodWaitError:
        _logger.exception("FloodWaitError: not sending message '%s", text)
    except errors.MessageNotModifiedError:
        # How to get original message text?
        pass


def is_other_user(message: Message) -> bool:
    """Return whether a message is sent from another user other than myself."""
    return (
        cast("User", message.sender).username != Settings.MY_USERNAME.get_secret_value()
    )


async def notify_error(
    message: Message,
    err_msg: str,
    exc: Exception | None = None,
) -> None:
    """
    Notify a user of an error, as well as myself. Also logs the error.

    `message`: The initial message sent by the user, which triggered the handler.
    `err_msg`: Error message to the user
    `exc`: Related exception, if any.
    """
    client = cast("TelegramClient", message.client)
    _err_msg = f"{err_msg}:\n<pre>{''.join(traceback.format_exception(exc, limit=5)) if exc else 'No additional details available'}</pre>"

    sender = cast("User", await message.get_sender())

    if exc is None:
        _logger.error(err_msg)
    else:
        _logger.error("%s: %s", err_msg, exc)

    if is_other_user(message):
        # Notify me
        await client.send_message(
            Settings.MY_USERNAME.get_secret_value(),
            f"Received error from {sender.first_name}:\n\n{_err_msg}",
            parse_mode="html",
        )

    await message.reply(f"Encountered error:\n\n{_err_msg}", parse_mode="html")


def get_sender_name(message: Message) -> str:
    """Return a message's sender's first_name."""
    sender = message.sender
    return sender.first_name if sender else "Unknown sender"


def ffprobe_get_duration_s(path: Path) -> float:
    """Get duration of a media file."""
    # Resolve to an absolute path so the security linter sees a trusted binary
    ffprobe = shutil.which("ffprobe") or "ffprobe"

    proc = subprocess.run(  # noqa: S603 - fixed argument list, no shell involved
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )

    return float(json.loads(proc.stdout)["format"]["duration"])


def fit_audio_bitrate_kbps(duration_s: float, max_bytes: int) -> int:
    """
    Return the Opus bitrate that keeps `duration_s` within `max_bytes`.

    Leaves 5% of the budget for container and stream overhead, and clamps the
    result to a range where speech remains intelligible.
    """
    if duration_s <= 0:
        return MAX_AUDIO_BITRATE_KBPS

    bitrate_kbps = int(max_bytes * 8 * 0.95 / duration_s / 1000)
    return max(MIN_AUDIO_BITRATE_KBPS, min(MAX_AUDIO_BITRATE_KBPS, bitrate_kbps))


async def reencode_audio_for_upload(source: Path, bitrate_kbps: int) -> Path:
    """
    Re-encode `source` to 16 kHz mono Opus, returning the new file's path.

    Re-encoding is lossy, but speech recognition only uses the 0-16 kHz band.
    """
    # Resolve to an absolute path so the security linter sees a trusted binary
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    destination = source.with_name(f"{source.stem}.upload.opus")

    proc = await asyncio.create_subprocess_exec(
        ffmpeg,
        "-nostdin",
        "-y",
        "-loglevel",
        "error",
        "-i",
        str(source),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "libopus",
        "-b:a",
        f"{bitrate_kbps}k",
        str(destination),
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await proc.communicate()

    if proc.returncode != 0:
        msg = (
            f"ffmpeg failed to re-encode {source.name}: "
            f"{stderr.decode(errors='replace')}"
        )
        raise ReencodeError(msg)

    _logger.info("Re-encoded %s to %s at %s kbps", source, destination, bitrate_kbps)
    return destination


async def notify_me(message: Message, text: str, file: Path | None) -> None:
    """
    Notify me with a message, optionally including a file.

    Also logs the message.

    Includes the sender's name.
    """
    if not is_other_user(message):
        return

    sender = get_sender_name(message)
    log_msg = f"Notification from {sender}:\n{text}"
    _logger.info(log_msg)

    await cast("TelegramClient", message.client).send_message(
        Settings.MY_USERNAME.get_secret_value(),
        log_msg,
        file=file.open("rb") if file else None,  # pyright: ignore[reportArgumentType]
        silent=True,
    )
