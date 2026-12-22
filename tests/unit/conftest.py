import logging
from collections.abc import Iterator

import pytest


@pytest.fixture(autouse=True)
def database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    """Supplies the required setting. Nothing listens on this port."""
    monkeypatch.setenv(
        "PENNYGATE_DATABASE_URL",
        "postgresql+asyncpg://user:db-password@127.0.0.1:1/test",
    )


@pytest.fixture(autouse=True)
def restore_root_logger() -> Iterator[None]:
    """Undoes configure_logging so tests do not depend on their order."""
    root = logging.getLogger()
    handlers = list(root.handlers)
    level = root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)
