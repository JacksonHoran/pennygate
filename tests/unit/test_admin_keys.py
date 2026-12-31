import pytest
from fastapi.testclient import TestClient

from pennygate import main
from pennygate.core import settings

_TOKEN = "test-admin-token-" + "x" * 32


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/admin/keys"),
        ("GET", "/admin/keys"),
        ("DELETE", "/admin/keys/00000000-0000-0000-0000-000000000000"),
    ],
)
@pytest.mark.parametrize(
    ("admin_token", "authorization"),
    [
        (_TOKEN, None),
        (_TOKEN, "Bearer wrong-token"),
        (None, None),
        (None, f"Bearer {_TOKEN}"),
    ],
)
def test_admin_route_needs_the_admin_token(
    method: str, path: str, admin_token: str | None, authorization: str | None
) -> None:
    app = main.create_app(
        settings.Settings(_env_file=None, admin_token=admin_token)
    )
    headers = {"Authorization": authorization} if authorization else {}

    # Nothing listens on the test database's port, so a 401 also proves that
    # the route did not run.
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.request(method, path, headers=headers)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "authentication_failed"
