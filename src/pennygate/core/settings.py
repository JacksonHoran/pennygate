"""Application settings, from the environment or an optional docker/.env."""

import functools

from pydantic import SecretStr
from pydantic import field_validator
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict


class Settings(BaseSettings):
    """PennyGate configuration.

    Every field is read from an environment variable named
    ``PENNYGATE_<FIELD>``, or from ``docker/.env``, relative to the working
    directory. Docker Compose reads the same file.
    This is the only place in the codebase that reads the environment.

    Attributes:
        environment: Deployment environment name, such as ``dev`` or
            ``prod``.
        log_level: Minimum level of log records to emit.
        database_url: SQLAlchemy URL of the PostgreSQL database, using the
            ``postgresql+asyncpg`` driver. Required. Secret, because it
            contains the database password.
    """

    model_config = SettingsConfigDict(
        env_prefix="PENNYGATE_",
        env_file="docker/.env",
        extra="ignore",
        hide_input_in_errors=True,
    )

    environment: str = "dev"
    log_level: str = "INFO"
    database_url: SecretStr

    @field_validator("database_url")
    @classmethod
    def database_url_requires_asyncpg(cls, value: SecretStr) -> SecretStr:
        """Rejects URLs that do not use the asyncpg driver.

        Args:
            value: The configured database URL.

        Returns:
            The URL unchanged when it starts with ``postgresql+asyncpg://``.

        Raises:
            ValueError: If the URL uses another driver or is not a URL. The
                message never includes the URL or its password.
        """
        if not value.get_secret_value().startswith("postgresql+asyncpg://"):
            raise ValueError("`postgresql+asyncpg://` is required")
        return value


@functools.lru_cache
def get_settings() -> Settings:
    """Returns the process-wide settings, read once and then cached.

    Returns:
        The application settings.
    """
    return Settings()  # type: ignore[call-arg]  # read from the environment
