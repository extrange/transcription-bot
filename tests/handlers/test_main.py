from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from telethon.events import StopPropagation

from transcription_bot.handlers.main import (
    _MAX_TRANSCRIPTION_ATTEMPTS,
    _get_transcript,
    _prepare_transcriber,
)
from transcription_bot.handlers.types import TranscriptionFailedError
from transcription_bot.transcribers.base import BaseTranscriber
from transcription_bot.transcribers.replicate.elevenlabs import ScribeTranscriber
from transcription_bot.transcribers.replicate.thomasmol import ThomasmolTranscriber
lazy from transcription_bot.types import PredictionStatus


class _FakeTranscriber(BaseTranscriber):
    def __init__(
        self, outcomes: list[tuple[str | None, PredictionStatus, str | None]]
    ) -> None:
        self.outcomes = outcomes
        self.sent_jobs = 0
        self._prediction_error: str | None = None

    @property
    def prediction_error(self) -> str | None:
        return self._prediction_error

    @staticmethod
    async def cancel(pred_id: str) -> None:
        pass

    async def get_result(self) -> tuple[str | None, PredictionStatus]:
        result, status, error = self.outcomes.pop(0)
        self._prediction_error = error
        return result, status

    async def send_job(
        self, file_url: str, log_cb: Any = None, update_interval: int = 3
    ) -> str:
        del file_url, log_cb, update_interval
        self.sent_jobs += 1
        return f"pred-{self.sent_jobs}"


def _make_reply_msg(attempts: int) -> tuple[Any, list[MagicMock]]:
    cancel_msgs = []
    for _ in range(attempts):
        cancel_msg = MagicMock()
        cancel_msg.delete = AsyncMock()
        cancel_msgs.append(cancel_msg)

    reply_msg = MagicMock()
    reply_msg.reply = AsyncMock(side_effect=cancel_msgs)
    reply_msg.edit = AsyncMock()
    return reply_msg, cancel_msgs


def test_prepare_transcriber_uses_whisper_for_short_audio():
    assert isinstance(_prepare_transcriber(3600), ThomasmolTranscriber)


def test_prepare_transcriber_uses_scribe_for_long_audio():
    assert isinstance(_prepare_transcriber(3601), ScribeTranscriber)


async def test_get_transcript_retries_failed_prediction():
    transcriber = _FakeTranscriber(
        [
            (None, "failed", "Prediction failed: Async prediction failed: ReadError:"),
            ("transcript text", "succeeded", None),
        ]
    )
    reply_msg, cancel_msgs = _make_reply_msg(2)

    result = await _get_transcript(
        transcriber, reply_msg, "https://example.com/audio.m4a"
    )

    assert result == "transcript text"
    assert transcriber.sent_jobs == 2
    assert [msg.delete.await_count for msg in cancel_msgs] == [1, 1]
    assert any("Retrying" in call.args[0] for call in reply_msg.edit.await_args_list)


async def test_get_transcript_retries_twice_then_raises_with_upstream_error(caplog):
    error = "Prediction failed: Async prediction failed: ReadError:"
    transcriber = _FakeTranscriber(
        [
            (None, "failed", "first failure"),
            (None, "failed", "second failure"),
            (None, "failed", error),
        ]
    )
    reply_msg, cancel_msgs = _make_reply_msg(_MAX_TRANSCRIPTION_ATTEMPTS)

    with caplog.at_level("WARNING"), pytest.raises(TranscriptionFailedError) as exc:
        await _get_transcript(transcriber, reply_msg, "https://example.com/audio.m4a")

    assert transcriber.sent_jobs == _MAX_TRANSCRIPTION_ATTEMPTS
    assert all(msg.delete.await_count == 1 for msg in cancel_msgs)
    assert "status='failed'" in str(exc.value)
    assert error in str(exc.value)
    assert "first failure" in caplog.text
    assert "second failure" in caplog.text


async def test_get_transcript_does_not_retry_canceled_prediction():
    transcriber = _FakeTranscriber([(None, "canceled", None)])
    reply_msg, cancel_msgs = _make_reply_msg(1)

    with pytest.raises(StopPropagation):
        await _get_transcript(transcriber, reply_msg, "https://example.com/audio.m4a")

    assert transcriber.sent_jobs == 1
    assert cancel_msgs[0].delete.await_count == 1
    reply_msg.edit.assert_awaited_with("Cancelled transcription.")
