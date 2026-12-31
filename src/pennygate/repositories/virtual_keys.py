"""Storage for virtual keys."""

import builtins
import decimal
import hashlib
import secrets
import uuid
from typing import TypedDict
from typing import Unpack

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from pennygate.db import models

_KEY_PREFIX = "pg_"


class KeySettings(TypedDict, total=False):
    """Optional settings of a new key. See ``models.VirtualKey``."""

    daily_budget_usd: decimal.Decimal | None
    monthly_budget_usd: decimal.Decimal | None
    allowed_models: list[str]
    semantic_cache_enabled: bool
    similarity_threshold: decimal.Decimal
    max_cacheable_temp: decimal.Decimal
    isolate_cache: bool


def _hash_key(plain_key: str) -> str:
    # A fast hash is safe here: keys are random, so they cannot be guessed.
    return hashlib.sha256(plain_key.encode()).hexdigest()


class VirtualKeyRepository:
    """Creates, finds and revokes virtual keys.

    Every method ends its transaction, even after only reading, so that a
    slow provider call afterwards does not hold a pooled connection.
    """

    def __init__(self, session: AsyncSession) -> None:
        """Creates a repository.

        Args:
            session: The session to use for every query.
        """
        self._session = session

    async def create(
        self, name: str, team_id: str, **settings: Unpack[KeySettings]
    ) -> tuple[models.VirtualKey, str]:
        """Creates a key.

        Args:
            name: Label for people.
            team_id: Team that owns the key.
            **settings: Settings that differ from the table's defaults.

        Returns:
            The stored key, and the plain key. The plain key cannot be read
            again, because only its hash is stored.
        """
        plain_key = _KEY_PREFIX + secrets.token_urlsafe(32)
        key = models.VirtualKey(
            key_hash=_hash_key(plain_key),
            name=name,
            team_id=team_id,
            **settings,
        )
        self._session.add(key)
        await self._session.flush()
        await self._session.refresh(key)
        await self._session.commit()
        return key, plain_key

    async def get_active_by_plain_key(
        self, plain_key: str
    ) -> models.VirtualKey | None:
        """Finds the key that a caller sent.

        Args:
            plain_key: The plain key.

        Returns:
            The key, or ``None`` if it is unknown or revoked.
        """
        key = await self._session.scalar(
            sa.select(models.VirtualKey).where(
                models.VirtualKey.key_hash == _hash_key(plain_key),
                models.VirtualKey.is_active,
            )
        )
        await self._session.commit()
        return key

    async def list(self) -> builtins.list[models.VirtualKey]:
        """Lists every key, including revoked ones.

        Returns:
            The keys, oldest first.
        """
        keys = await self._session.scalars(
            sa.select(models.VirtualKey).order_by(
                models.VirtualKey.created_at, models.VirtualKey.id
            )
        )
        result = [*keys]
        await self._session.commit()
        return result

    async def revoke(self, key_id: uuid.UUID) -> bool:
        """Stops a key from working.

        Revoking a key again keeps the time it was first revoked.

        Args:
            key_id: The key's ID.

        Returns:
            Whether a key has this ID.
        """
        found = await self._session.scalar(
            sa.update(models.VirtualKey)
            .where(models.VirtualKey.id == key_id)
            .values(
                is_active=False,
                revoked_at=sa.func.coalesce(
                    models.VirtualKey.revoked_at, sa.func.now()
                ),
            )
            .returning(models.VirtualKey.id)
        )
        await self._session.commit()
        return found is not None
