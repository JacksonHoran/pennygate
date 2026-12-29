"""Registers two example models for local development.

Run it from the repository root, after applying the migrations:

    uv run python scripts/seed_models.py

A model that is already registered is left unchanged. Check the prices before
you rely on them: they are the providers' list prices of 2026-12-22.
"""

import asyncio
import decimal
import logging

from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from pennygate.core import logging as logging_module
from pennygate.core import settings as settings_module
from pennygate.db import models
from pennygate.db import session as db_session

logger = logging.getLogger(__name__)

# Models with one price at any prompt length, because the registry cannot
# store a second price for long prompts.
_EXAMPLES: list[dict[str, object]] = [
    {
        "model_name": "gpt-5.4-mini",
        "provider": "openai",
        "input_cost_per_1m_tokens": decimal.Decimal("0.75"),
        "output_cost_per_1m_tokens": decimal.Decimal("4.50"),
        "max_output_tokens": 128_000,
    },
    {
        "model_name": "claude-sonnet-5-6",
        "provider": "anthropic",
        "input_cost_per_1m_tokens": decimal.Decimal("2"),
        "output_cost_per_1m_tokens": decimal.Decimal("10"),
        "max_output_tokens": 128_000,
    },
]


async def seed(session: AsyncSession) -> list[str]:
    """Adds the example models that are not registered yet.

    Args:
        session: The session to use.

    Returns:
        Names of the models that were added.
    """
    added = await session.scalars(
        postgresql.insert(models.ModelPricing)
        .values(_EXAMPLES)
        .on_conflict_do_nothing()
        .returning(models.ModelPricing.model_name)
    )
    names = sorted(added)
    await session.commit()
    return names


async def _main() -> None:
    settings = settings_module.get_settings()
    logging_module.configure_logging(settings)
    engine = db_session.create_engine(settings)
    try:
        async with db_session.create_sessionmaker(engine)() as session:
            logger.info("Added models: %s", await seed(session))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(_main())
