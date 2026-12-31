import logging
from typing import Any

import httpx2
import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient

from pennygate import main
from pennygate.api import dependencies
from pennygate.core import logging as logging_module
from pennygate.core import settings

_TOKEN = "test-admin-token-" + "x" * 32


def _post(
    admin_token: str | None, authorization: str | None, content: str = "{}"
) -> httpx2.Response:
    """Calls a protected test route that expects a JSON object."""
    router = APIRouter(route_class=dependencies.AdminRoute)

    @router.post("/protected")
    async def protected(body: dict[str, Any]) -> str:
        return "allowed"

    app = main.create_app(
        settings.Settings(_env_file=None, admin_token=admin_token)
    )
    app.include_router(router)
    headers = {b"Content-Type": b"application/json"}
    if authorization is not None:
        # Bytes, because the test client rejects text that is not ASCII.
        headers[b"Authorization"] = authorization.encode()
    client = TestClient(app, raise_server_exceptions=False)
    return client.post("/protected", content=content, headers=headers)


@pytest.mark.parametrize("scheme", ["Bearer", "bearer"])
def test_admin_token_is_accepted(scheme: str) -> None:
    response = _post(_TOKEN, f"{scheme} {_TOKEN}")

    assert response.status_code == 200
    assert response.json() == "allowed"


def test_admin_token_with_non_ascii_characters_is_accepted() -> None:
    token = "tök€n-" + "x" * 32

    assert _post(token, f"Bearer {token}").status_code == 200


@pytest.mark.parametrize(
    "authorization",
    [
        None,
        "",
        "Bearer",
        "Bearer ",
        f"Bearer {_TOKEN}x",
        f"Bearer {_TOKEN[:-1]}",
        f"Basic {_TOKEN}",
        _TOKEN,
        "Bearer pg_a-virtual-key",
        "Bearer tök€n",
    ],
)
def test_other_credentials_are_rejected(authorization: str | None) -> None:
    response = _post(_TOKEN, authorization)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "authentication_failed"


@pytest.mark.parametrize(
    "authorization", [None, "Bearer ", "Bearer None", f"Bearer {_TOKEN}"]
)
def test_every_request_is_rejected_when_no_token_is_configured(
    authorization: str | None,
) -> None:
    assert _post(None, authorization).status_code == 401


def test_token_is_checked_before_the_body_is_read() -> None:
    malformed = "{bad"

    assert _post(_TOKEN, None, malformed).status_code == 401
    assert _post(_TOKEN, f"Bearer {_TOKEN}", malformed).status_code == 400


def test_rejected_token_is_not_logged_or_returned(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)

    response = _post(_TOKEN, "Bearer wrong-secret")

    formatter = logging_module.JsonFormatter()
    lines = "\n".join(formatter.format(record) for record in caplog.records)
    assert lines
    for secret in ("wrong-secret", _TOKEN):
        assert secret not in lines
        assert secret not in response.text
