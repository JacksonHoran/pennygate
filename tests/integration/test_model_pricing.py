import decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from pennygate.core import errors
from pennygate.db import models
from pennygate.repositories import model_pricing
from pennygate.services import routing
from scripts import seed_models

pytestmark = pytest.mark.anyio


async def test_seeded_model_is_found_with_decimal_prices(
    db_session: AsyncSession,
) -> None:
    await seed_models.seed(db_session)
    db_session.expunge_all()
    repository = model_pricing.ModelPricingRepository(db_session)

    model = await repository.get("gpt-5.4-mini")

    assert model is not None
    assert model.provider == "openai"
    assert isinstance(model.input_cost_per_1m_tokens, decimal.Decimal)
    assert model.input_cost_per_1m_tokens == decimal.Decimal("0.75")
    assert isinstance(model.output_cost_per_1m_tokens, decimal.Decimal)
    assert model.output_cost_per_1m_tokens == decimal.Decimal("4.50")
    assert model.max_output_tokens == 128_000


async def test_unregistered_model_is_not_found(
    db_session: AsyncSession,
) -> None:
    repository = model_pricing.ModelPricingRepository(db_session)

    assert await repository.get("gpt-5.4-mini") is None


# Needs the real database: a fake registry accepts a null character.
async def test_model_name_with_a_null_character_is_an_invalid_request(
    db_session: AsyncSession,
) -> None:
    service = routing.RoutingService(
        model_pricing.ModelPricingRepository(db_session)
    )
    key = models.VirtualKey(team_id="team-a", allowed_models=[])

    with pytest.raises(errors.InvalidRequestError):
        await service.resolve(key, "a\x00b")


async def test_seeding_again_keeps_changed_prices(
    db_session: AsyncSession,
) -> None:
    repository = model_pricing.ModelPricingRepository(db_session)
    first = await seed_models.seed(db_session)
    model = await repository.get("gpt-5.4-mini")
    assert model is not None
    model.input_cost_per_1m_tokens = decimal.Decimal("9")
    await db_session.commit()

    second = await seed_models.seed(db_session)

    assert first == ["claude-sonnet-5-6", "gpt-5.4-mini"]
    assert second == []
    await db_session.refresh(model)
    assert model.input_cost_per_1m_tokens == decimal.Decimal("9")
