import pytest
from fastapi.testclient import TestClient

from pennygate import main
from pennygate.core import settings


def test_healthz_returns_ok() -> None:
    app = main.create_app(settings.Settings(_env_file=None))

    with TestClient(app) as client:
        response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_docs_routes_are_not_served(path: str) -> None:
    app = main.create_app(settings.Settings(_env_file=None))

    with TestClient(app) as client:
        response = client.get(path)

    assert response.status_code == 404
