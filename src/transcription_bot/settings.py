"""Runtime settings, read from environment variables.

`REPLICATE_API_TOKEN` is intentionally absent: the Replicate SDK reads it
directly from the environment.
"""

import logging
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class _Settings(BaseSettings):
    """All runtime configuration, supplied as environment variables."""

    model_config = SettingsConfigDict(extra="ignore")

    # Required: no sensible default.
    API_HASH: SecretStr
    API_ID: int
    MY_USERNAME: SecretStr
    OPENAI_API_KEY: SecretStr

    # Optional: sane defaults, overridable from the environment.
    SESSION_FILE: Path = Path("credentials/account.session")
    MODEL_VERSION: str = Field(
        default="latest",
        description=(
            "Replicate model version to use for transcription. Use 'latest' to "
            "always run the model's newest version, or pin a specific version "
            "hash for reproducible results."
        ),
    )
    LONG_AUDIO_THRESHOLD_S: int = Field(
        default=3600,
        description=(
            "Use the long-audio transcriber for files longer than this many "
            "seconds. The default Whisper model cannot normalize audio much "
            "longer than two hours before its worker runs out of disk."
        ),
    )
    SCRIBE_MODEL_VERSION: str = Field(
        default="latest",
        description=(
            "Replicate model version for elevenlabs/scribe-v2, used for long "
            "audio. Use 'latest' or pin a version hash."
        ),
    )
    OPENAI_BASE_URL: str = "https://api.openai.com/v1"
    OPENAI_MODEL_NAME: str = "gpt-4o-mini"
    TZ: str = "Asia/Singapore"
    LOG_LEVEL: str = "INFO"

    @field_validator("LOG_LEVEL")
    @classmethod
    def _check_log_level(cls, v: str) -> str:
        if v not in logging.getLevelNamesMapping():
            msg = f"'{v}' is not a valid log level"
            raise ValueError(msg)
        return v


Settings = _Settings.model_validate({})
