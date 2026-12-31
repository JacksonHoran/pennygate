"""Application settings, from the environment or an optional docker/.env."""

import functools
import typing
from typing import Annotated

from pydantic import Field
from pydantic import SecretStr
from pydantic import field_validator
from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict

_LOG_LEVELS: typing.Final = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


class Settings(BaseSettings):
    """PennyGate configuration.

    Every field is read from an environment variable named
    ``PENNYGATE_<FIELD>``, or from ``docker/.env``, relative to the working
    directory. Docker Compose reads the same file.
    This is the only place in the codebase that reads the environment.

    Attributes:
        environment: Deployment environment name, such as ``dev`` or
            ``prod``.
        log_level: Minimum level of log records to emit: ``DEBUG``,
            ``INFO``, ``WARNING``, ``ERROR`` or ``CRITICAL``, in any letter
            case. Stored in upper case.
        database_url: SQLAlchemy URL of the PostgreSQL database, using the
            ``postgresql+asyncpg`` driver. Required. Secret, because it
            contains the database password.
        admin_token: Secret that protects the admin API, at least 32
            characters long, with no whitespace around it. Without it, every
            admin route returns ``401`` (ADR 0008).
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
    admin_token: Annotated[SecretStr, Field(min_length=32)] | None = None

    @field_validator("log_level")
    @classmethod
    def log_level_is_known(cls, value: str) -> str:
        """Accepts a standard level name in any letter case.

        Args:
            value: The configured log level.

        Returns:
            The level name in upper case.

        Raises:
            ValueError: If the value is not a standard level name.
        """
        level = value.upper()
        if level not in _LOG_LEVELS:
            raise ValueError(f"must be one of {', '.join(_LOG_LEVELS)}")
        return level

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

    @field_validator("admin_token")
    @classmethod
    def admin_token_has_no_outer_whitespace(
        cls, value: SecretStr | None
    ) -> SecretStr | None:
        """Rejects a token that no request could match.

        HTTP servers strip whitespace around header values, so a token that
        ends in a line break, for example, would never equal the one sent.

        Args:
            value: The configured admin token.

        Returns:
            The token unchanged.

        Raises:
            ValueError: If the token starts or ends with whitespace. The
                message never includes the token.
        """
        if value is not None:
            token = value.get_secret_value()
            if token != token.strip():
                raise ValueError("must not start or end with whitespace")
        return value


@functools.lru_cache
def get_settings() -> Settings:
    """Returns the process-wide settings, read once and then cached.

    Returns:
        The application settings.
    """
    return Settings()  # type: ignore[call-arg]  # read from the environment
