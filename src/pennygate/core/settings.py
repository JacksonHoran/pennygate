"""Application settings, read from the environment and an optional .env."""

import functools

from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict


class Settings(BaseSettings):
    """PennyGate configuration.

    Every field is read from an environment variable named
    ``PENNYGATE_<FIELD>``, or from a ``.env`` file in the working directory.
    This is the only place in the codebase that reads the environment.

    Attributes:
        environment: Deployment environment name, such as ``dev`` or
            ``prod``.
        log_level: Minimum level of log records to emit.
    """

    model_config = SettingsConfigDict(
        env_prefix="PENNYGATE_",
        env_file=".env",
        extra="ignore",
    )

    environment: str = "dev"
    log_level: str = "INFO"


@functools.lru_cache
def get_settings() -> Settings:
    """Returns the process-wide settings, read once and then cached.

    Returns:
        The application settings.
    """
    return Settings()
