import json
import logging
import uuid
from typing import Any

import httpx2
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from pennygate.core import logging as logging_module
from pennygate.repositories import virtual_keys
from tests.integration import conftest

pytestmark = pytest.mark.anyio

_ADMIN = {"Authorization": f"Bearer {conftest.ADMIN_TOKEN}"}
_NEW_KEY = {"name": "support bot", "team_id": "team-a"}


async def _create(client: httpx2.AsyncClient, **settings: Any) -> Any:
    response = await client.post(
        "/admin/keys", json={**_NEW_KEY, **settings}, headers=_ADMIN
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_created_key_works_and_gets_the_documented_defaults(
    api_client: httpx2.AsyncClient, db_session: AsyncSession
) -> None:
    created = await _create(api_client)

    repository = virtual_keys.VirtualKeyRepository(db_session)
    stored = await repository.get_active_by_plain_key(created.pop("key"))
    assert stored is not None
    assert created.pop("created_at")
    assert created == {
        "id": str(stored.id),
        "name": "support bot",
        "team_id": "team-a",
        "daily_budget_usd": None,
        "monthly_budget_usd": None,
        "allowed_models": [],
        "semantic_cache_enabled": False,
        "similarity_threshold": "0.920",
        "max_cacheable_temp": "0.00",
        "isolate_cache": False,
        "is_active": True,
        "revoked_at": None,
    }


async def test_created_key_keeps_every_setting(
    api_client: httpx2.AsyncClient,
) -> None:
    settings = {
        # Text, so that no client reads money as a float.
        "daily_budget_usd": "10.500001",
        "monthly_budget_usd": "200.000000",
        "allowed_models": ["gpt-5.4-mini"],
        "semantic_cache_enabled": True,
        "similarity_threshold": "0.950",
        "max_cacheable_temp": "0.50",
        "isolate_cache": True,
    }

    created = await _create(api_client, **settings)

    assert settings.items() <= created.items()


async def test_created_key_shows_the_same_numbers_as_the_list(
    api_client: httpx2.AsyncClient,
) -> None:
    created = await _create(
        api_client,
        daily_budget_usd=10.5,
        monthly_budget_usd="1E+3",
        similarity_threshold="0.9",
    )
    del created["key"]

    assert created["daily_budget_usd"] == "10.500000"
    assert created["monthly_budget_usd"] == "1000.000000"
    response = await api_client.get("/admin/keys", headers=_ADMIN)
    assert response.json() == [created]


async def test_response_with_the_plain_key_must_not_be_stored(
    api_client: httpx2.AsyncClient,
) -> None:
    response = await api_client.post(
        "/admin/keys", json=_NEW_KEY, headers=_ADMIN
    )

    assert response.status_code == 201
    assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize(
    "invalid",
    [
        {"name": ""},
        {"name": "a\x00b"},
        {"name": "\ud800"},
        {"team_id": None},
        {"daily_budget_usd": -1},
        {"daily_budget_usd": "0.0000001"},
        {"daily_budget_usd": "1000000"},
        {"daily_budget_usd": "NaN"},
        {"allowed_models": [""]},
        {"similarity_threshold": 1.1},
        {"max_cacheable_temp": 2.01},
        {"dayly_budget_usd": 1},
    ],
)
async def test_invalid_key_settings_are_rejected(
    api_client: httpx2.AsyncClient, invalid: dict[str, Any]
) -> None:
    response = await api_client.post(
        "/admin/keys",
        # Escaped, because UTF-8 cannot encode every invalid name.
        content=json.dumps({**_NEW_KEY, **invalid}),
        headers={**_ADMIN, "Content-Type": "application/json"},
    )

    assert response.status_code == 400
    field = next(iter(invalid))
    assert f"body.{field}" in response.json()["error"]["message"]


async def test_list_shows_keys_without_secrets(
    api_client: httpx2.AsyncClient, db_session: AsyncSession
) -> None:
    created = await _create(api_client)
    plain_key = created.pop("key")
    repository = virtual_keys.VirtualKeyRepository(db_session)
    stored = await repository.get_active_by_plain_key(plain_key)
    assert stored is not None

    response = await api_client.get("/admin/keys", headers=_ADMIN)

    assert response.status_code == 200
    assert response.json() == [created]
    assert "key_hash" not in response.text
    assert stored.key_hash not in response.text
    assert plain_key not in response.text


async def test_revoked_key_stops_working(
    api_client: httpx2.AsyncClient, db_session: AsyncSession
) -> None:
    created = await _create(api_client)
    path = f"/admin/keys/{created['id']}"

    first = await api_client.delete(path, headers=_ADMIN)
    second = await api_client.delete(path, headers=_ADMIN)

    assert (first.status_code, first.content) == (204, b"")
    assert second.status_code == 204
    repository = virtual_keys.VirtualKeyRepository(db_session)
    assert await repository.get_active_by_plain_key(created["key"]) is None


async def test_revoking_an_unknown_id_returns_404(
    api_client: httpx2.AsyncClient,
) -> None:
    response = await api_client.delete(
        f"/admin/keys/{uuid.uuid4()}", headers=_ADMIN
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


async def test_virtual_key_does_not_work_on_admin_routes(
    api_client: httpx2.AsyncClient,
) -> None:
    created = await _create(api_client)
    virtual = {"Authorization": f"Bearer {created['key']}"}
    path = f"/admin/keys/{created['id']}"

    responses = [
        await api_client.post("/admin/keys", json=_NEW_KEY, headers=virtual),
        await api_client.get("/admin/keys", headers=virtual),
        await api_client.delete(path, headers=virtual),
    ]

    assert [response.status_code for response in responses] == [401] * 3


async def test_secrets_are_not_logged(
    api_client: httpx2.AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)

    created = await _create(api_client)
    await api_client.get("/admin/keys", headers=_ADMIN)

    formatter = logging_module.JsonFormatter()
    lines = "\n".join(formatter.format(record) for record in caplog.records)
    assert lines
    assert created["key"] not in lines
    assert conftest.ADMIN_TOKEN not in lines
