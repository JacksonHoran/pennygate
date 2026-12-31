import datetime
import decimal
import hashlib
import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from pennygate.repositories import virtual_keys

pytestmark = pytest.mark.anyio


async def test_created_key_is_found_by_its_plain_key(
    db_session: AsyncSession,
) -> None:
    repository = virtual_keys.VirtualKeyRepository(db_session)
    created, plain_key = await repository.create("support bot", "team-a")

    found = await repository.get_active_by_plain_key(plain_key)

    assert found is not None
    assert found.id == created.id
    assert plain_key.startswith("pg_")
    assert len(plain_key) == len("pg_") + 43


async def test_new_key_gets_the_documented_defaults(
    db_session: AsyncSession,
) -> None:
    repository = virtual_keys.VirtualKeyRepository(db_session)

    key, _ = await repository.create("support bot", "team-a")

    assert key.name == "support bot"
    assert key.team_id == "team-a"
    assert key.daily_budget_usd is None
    assert key.monthly_budget_usd is None
    assert key.allowed_models == []
    assert key.semantic_cache_enabled is False
    assert key.similarity_threshold == decimal.Decimal("0.920")
    assert key.max_cacheable_temp == decimal.Decimal("0.00")
    assert key.isolate_cache is False
    assert key.is_active is True
    assert key.created_at.utcoffset() == datetime.timedelta(0)
    assert key.revoked_at is None


async def test_key_settings_are_stored_exactly(
    db_session: AsyncSession,
) -> None:
    repository = virtual_keys.VirtualKeyRepository(db_session)
    budget = decimal.Decimal("123456.789012")

    _, plain_key = await repository.create(
        "support bot",
        "team-a",
        daily_budget_usd=budget,
        allowed_models=["gpt-4o-mini"],
        isolate_cache=True,
    )
    db_session.expunge_all()
    found = await repository.get_active_by_plain_key(plain_key)

    assert found is not None
    assert isinstance(found.daily_budget_usd, decimal.Decimal)
    assert found.daily_budget_usd == budget
    assert found.allowed_models == ["gpt-4o-mini"]
    assert found.isolate_cache is True


async def test_revoked_key_is_not_found(db_session: AsyncSession) -> None:
    repository = virtual_keys.VirtualKeyRepository(db_session)
    revoked, revoked_plain_key = await repository.create("old", "team-a")
    _, other_plain_key = await repository.create("new", "team-a")

    assert await repository.revoke(revoked.id) is True

    assert await repository.get_active_by_plain_key(revoked_plain_key) is None
    assert await repository.get_active_by_plain_key(other_plain_key) is not None
    await db_session.refresh(revoked)
    assert revoked.is_active is False
    assert revoked.revoked_at is not None


async def test_revoking_again_keeps_the_first_time(
    db_session: AsyncSession,
) -> None:
    repository = virtual_keys.VirtualKeyRepository(db_session)
    key, _ = await repository.create("old", "team-a")
    first = datetime.datetime(2026, 1, 1, tzinfo=datetime.UTC)
    key.is_active = False
    key.revoked_at = first
    await db_session.commit()

    assert await repository.revoke(key.id) is True

    await db_session.refresh(key)
    assert key.revoked_at == first


async def test_revoking_an_unknown_id_changes_no_key(
    db_session: AsyncSession,
) -> None:
    repository = virtual_keys.VirtualKeyRepository(db_session)
    key, _ = await repository.create("support bot", "team-a")

    assert await repository.revoke(uuid.uuid4()) is False

    await db_session.refresh(key)
    assert key.is_active is True


async def test_unknown_plain_key_is_not_found(
    db_session: AsyncSession,
) -> None:
    repository = virtual_keys.VirtualKeyRepository(db_session)

    assert await repository.get_active_by_plain_key("pg_unknown") is None


async def test_list_includes_revoked_keys(db_session: AsyncSession) -> None:
    repository = virtual_keys.VirtualKeyRepository(db_session)
    active, _ = await repository.create("new", "team-a")
    revoked, _ = await repository.create("old", "team-b")
    await repository.revoke(revoked.id)

    listed = await repository.list()

    assert {key.id for key in listed} == {active.id, revoked.id}


async def test_plain_key_is_never_stored(db_session: AsyncSession) -> None:
    repository = virtual_keys.VirtualKeyRepository(db_session)
    _, plain_key = await repository.create("support bot", "team-a")

    row = (
        await db_session.execute(sa.text("SELECT * FROM virtual_keys"))
    ).one()

    assert plain_key not in str(row)
    assert (
        row._mapping["key_hash"]
        == hashlib.sha256(plain_key.encode()).hexdigest()
    )
