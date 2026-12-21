import pytest

from pennygate.core import settings


def test_settings_reads_log_level_from_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PENNYGATE_LOG_LEVEL", "DEBUG")

    assert settings.Settings(_env_file=None).log_level == "DEBUG"


def test_settings_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PENNYGATE_ENVIRONMENT", raising=False)
    monkeypatch.delenv("PENNYGATE_LOG_LEVEL", raising=False)

    loaded = settings.Settings(_env_file=None)

    assert loaded.environment == "dev"
    assert loaded.log_level == "INFO"
