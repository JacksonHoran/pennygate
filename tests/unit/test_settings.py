import pathlib

import pydantic
import pytest

from pennygate import main
from pennygate.core import settings


def test_settings_reads_log_level_from_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PENNYGATE_LOG_LEVEL", "DEBUG")

    assert settings.Settings(_env_file=None).log_level == "DEBUG"


@pytest.mark.parametrize(
    ("configured", "stored"),
    [
        ("debug", "DEBUG"),
        ("Info", "INFO"),
        ("warning", "WARNING"),
        ("ERROR", "ERROR"),
        ("cRiTiCaL", "CRITICAL"),
    ],
)
def test_settings_accepts_log_level_in_any_letter_case(
    monkeypatch: pytest.MonkeyPatch, configured: str, stored: str
) -> None:
    monkeypatch.setenv("PENNYGATE_LOG_LEVEL", configured)

    assert settings.Settings(_env_file=None).log_level == stored


@pytest.mark.parametrize("level", ["verbose", ""])
def test_settings_rejects_unknown_log_level(
    monkeypatch: pytest.MonkeyPatch, level: str
) -> None:
    monkeypatch.setenv("PENNYGATE_LOG_LEVEL", level)

    with pytest.raises(pydantic.ValidationError, match="log_level"):
        settings.Settings(_env_file=None)


def test_settings_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PENNYGATE_ENVIRONMENT", raising=False)
    monkeypatch.delenv("PENNYGATE_LOG_LEVEL", raising=False)

    loaded = settings.Settings(_env_file=None)

    assert loaded.environment == "dev"
    assert loaded.log_level == "INFO"


def test_settings_requires_database_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("PENNYGATE_DATABASE_URL")

    with pytest.raises(pydantic.ValidationError, match="database_url"):
        settings.Settings(_env_file=None)


def test_settings_reads_env_file_in_docker_folder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    monkeypatch.delenv("PENNYGATE_LOG_LEVEL", raising=False)
    monkeypatch.chdir(tmp_path)
    env_file = tmp_path / "docker" / ".env"
    env_file.parent.mkdir()
    env_file.write_text("PENNYGATE_LOG_LEVEL=DEBUG\n")

    assert settings.Settings().log_level == "DEBUG"


def test_admin_token_can_be_left_out(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PENNYGATE_ADMIN_TOKEN", raising=False)

    assert settings.Settings(_env_file=None).admin_token is None


def test_admin_token_of_32_characters_is_accepted_and_hidden(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = "hunter2-" + "x" * 24
    monkeypatch.setenv("PENNYGATE_ADMIN_TOKEN", token)

    loaded = settings.Settings(_env_file=None)

    assert loaded.admin_token is not None
    assert loaded.admin_token.get_secret_value() == token
    assert "hunter2" not in repr(loaded)


@pytest.mark.parametrize("token", ["", "hunter2-" + "x" * 23])
def test_short_admin_token_stops_startup_without_showing_it(
    monkeypatch: pytest.MonkeyPatch, token: str
) -> None:
    monkeypatch.setenv("PENNYGATE_ADMIN_TOKEN", token)
    # The app factory reads the cached settings, as it does in production.
    settings.get_settings.cache_clear()

    with pytest.raises(pydantic.ValidationError, match="admin_token") as error:
        main.create_app()

    assert "hunter2" not in str(error.value)


@pytest.mark.parametrize(
    "token", ["hunter2-" + "x" * 32 + "\n", " hunter2-" + "x" * 32, " " * 32]
)
def test_admin_token_with_outer_whitespace_is_rejected_without_showing_it(
    monkeypatch: pytest.MonkeyPatch, token: str
) -> None:
    monkeypatch.setenv("PENNYGATE_ADMIN_TOKEN", token)

    with pytest.raises(pydantic.ValidationError, match="whitespace") as error:
        settings.Settings(_env_file=None)

    assert "hunter2" not in str(error.value)


def test_settings_repr_hides_database_password() -> None:
    loaded = settings.Settings(_env_file=None)

    assert "db-password" in loaded.database_url.get_secret_value()
    assert "db-password" not in repr(loaded)


def test_settings_error_hides_other_values_from_env_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    monkeypatch.delenv("PENNYGATE_DATABASE_URL")
    env_file = tmp_path / ".env"
    env_file.write_text("PENNYGATE_DATABSE_URL=hunter2\n")

    with pytest.raises(pydantic.ValidationError) as error:
        settings.Settings(_env_file=env_file)

    assert "database_url" in str(error.value)
    assert "hunter2" not in str(error.value)


def test_settings_accepts_asyncpg_database_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url = "postgresql+asyncpg://user:s3cret@db.internal:5432/pennygate"
    monkeypatch.setenv("PENNYGATE_DATABASE_URL", url)

    loaded = settings.Settings(_env_file=None)

    assert loaded.database_url.get_secret_value() == url


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://user:s3cret@db.internal:5432/pennygate",
        "postgresql+psycopg://user:s3cret@db.internal:5432/pennygate",
        "POSTGRESQL+ASYNC://user:s3cret@db.internal:5432/pennygate",
        "not a url s3cret",
    ],
)
def test_settings_rejects_database_url_without_asyncpg_prefix(
    monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    monkeypatch.setenv("PENNYGATE_DATABASE_URL", url)

    with pytest.raises(pydantic.ValidationError) as error:
        settings.Settings(_env_file=None)

    assert "`postgresql+asyncpg://` is required" in str(error.value)
    assert "s3cret" not in str(error.value)
