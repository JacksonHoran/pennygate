from typing import Annotated

import fastapi
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.ext.asyncio import AsyncSession

from pennygate import main
from pennygate.core import settings
from pennygate.db import session as db_session


def test_get_session_provides_session_on_the_app_engine() -> None:
    app = main.create_app(settings.Settings(_env_file=None))
    sessions: list[AsyncSession] = []

    @app.get("/session")
    async def use_session(
        session: Annotated[
            AsyncSession, fastapi.Depends(db_session.get_session)
        ],
    ) -> None:
        sessions.append(session)

    with TestClient(app) as client:
        assert client.get("/session").status_code == 200
        assert client.get("/session").status_code == 200
        assert sessions[0].bind is app.state.db_engine

    assert sessions[0] is not sessions[1]


def test_engine_is_disposed_on_shutdown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    disposed: list[AsyncEngine] = []

    async def record_dispose(self: AsyncEngine) -> None:
        disposed.append(self)

    monkeypatch.setattr(AsyncEngine, "dispose", record_dispose)
    app = main.create_app(settings.Settings(_env_file=None))

    with TestClient(app):
        assert disposed == []

    assert disposed == [app.state.db_engine]


def test_engine_checks_pooled_connections_before_use() -> None:
    engine = db_session.create_engine(settings.Settings(_env_file=None))

    # SQLAlchemy has no public accessor for this option.
    assert engine.pool._pre_ping is True


def test_engine_hides_bound_values_in_errors() -> None:
    engine = db_session.create_engine(settings.Settings(_env_file=None))

    assert engine.sync_engine.hide_parameters is True
