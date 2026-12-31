"""Creates, lists and revokes virtual keys for operators."""

import builtins
import uuid
from typing import Unpack

from pennygate.core import errors
from pennygate.db import models
from pennygate.repositories import virtual_keys


class VirtualKeyService:
    """Manages virtual keys."""

    def __init__(self, repository: virtual_keys.VirtualKeyRepository) -> None:
        """Creates the service.

        Args:
            repository: Where keys are stored.
        """
        self._repository = repository

    async def create(
        self,
        name: str,
        team_id: str,
        **settings: Unpack[virtual_keys.KeySettings],
    ) -> tuple[models.VirtualKey, str]:
        """Creates a key.

        Args:
            name: Label for people.
            team_id: Team that owns the key.
            **settings: Settings that differ from the defaults.

        Returns:
            The stored key, and the plain key, which cannot be read again.
        """
        return await self._repository.create(name, team_id, **settings)

    async def list(self) -> builtins.list[models.VirtualKey]:
        """Lists every key, including revoked ones.

        Returns:
            The keys, oldest first.
        """
        return await self._repository.list()

    async def revoke(self, key_id: uuid.UUID) -> None:
        """Stops a key from working. Revoking it again changes nothing.

        Args:
            key_id: The key's ID.

        Raises:
            NotFoundError: No key has this ID. Reported so that a mistyped ID
                does not look like a revoked key.
        """
        if not await self._repository.revoke(key_id):
            raise errors.NotFoundError(f"No key has the ID {key_id}")
