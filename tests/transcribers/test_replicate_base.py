import logging
from typing import TYPE_CHECKING, Any, cast
from unittest.mock import AsyncMock, MagicMock

from transcription_bot.transcribers.replicate.base import ReplicateTranscriberBase

if TYPE_CHECKING:
    from replicate.prediction import Prediction


class _DummyTranscriber(ReplicateTranscriberBase):
    def _get_model_name(self) -> str:
        return "test/model"

    def _get_model_params(self, file_url: str) -> dict[str, Any]:
        return {"file_url": file_url}

    def _process_output(self, model_output: Any) -> str:
        return str(model_output)


async def test_get_result_logs_upstream_error_and_status(caplog):
    transcriber = _DummyTranscriber()
    prediction = MagicMock()
    prediction.id = "prediction-123"
    prediction.status = "failed"
    prediction.error = "Prediction failed: Async prediction failed: ReadError:"
    prediction.logs = ""
    prediction.metrics = {"predict_time": 1.0}
    prediction.output = None
    prediction.async_wait = AsyncMock()
    transcriber.prediction = cast("Prediction", prediction)

    with caplog.at_level(logging.ERROR):
        result, status = await transcriber.get_result()

    assert result is None
    assert status == "failed"
    assert transcriber.prediction_error == prediction.error
    assert "prediction-123" in caplog.text
    assert "failed" in caplog.text
    assert prediction.error in caplog.text
