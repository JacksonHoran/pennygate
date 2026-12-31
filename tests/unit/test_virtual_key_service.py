import uuid

import pytest

from pennygate.core import errors
from pennygate.db import models
from pennygate.repositories import virtual_keys as repository_module
from pennygate.services import virtual_keys

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class _FakeRepository(repository_module.VirtualKeyRepository):
    def __init__(self) -> None:
        self.keys: dict[uuid.UUID, models.VirtualKey] = {}

    async def create(
        self, name: str, team_id: str, **settings: object
    ) -> tuple[models.VirtualKey, str]:
        key = models.VirtualKey(
            id=uuid.uuid4(), name=name, team_id=team_id, **settings
        )
        self.keys[key.id] = key
        return key, "pg_plain"

    async def list(self) -> list[models.VirtualKey]:
        return [*self.keys.values()]

    async def revoke(self, key_id: uuid.UUID) -> bool:
        if key_id not in self.keys:
            return False
        self.keys[key_id].is_active = False
        return True


@pytest.fixture
def service() -> virtual_keys.VirtualKeyService:
    return virtual_keys.VirtualKeyService(_FakeRepository())


async def test_created_key_keeps_its_settings_and_is_listed(
    service: virtual_keys.VirtualKeyService,
) -> None:
    key, plain_key = await service.create(
        "support bot", "team-a", isolate_cache=True
    )

    assert plain_key == "pg_plain"
    assert (key.name, key.team_id) == ("support bot", "team-a")
    assert key.isolate_cache is True
    assert await service.list() == [key]


async def test_revoking_twice_succeeds(
    service: virtual_keys.VirtualKeyService,
) -> None:
    key, _ = await service.create("support bot", "team-a")

    await service.revoke(key.id)
    await service.revoke(key.id)

    assert key.is_active is False


async def test_revoking_an_unknown_id_raises_not_found(
    service: virtual_keys.VirtualKeyService,
) -> None:
    key_id = uuid.uuid4()

    with pytest.raises(errors.NotFoundError, match=str(key_id)):
        await service.revoke(key_id)
