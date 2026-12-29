"""Storage for the model registry."""

from sqlalchemy.ext.asyncio import AsyncSession

from pennygate.db import models


class ModelPricingRepository:
    """Looks up registered models.

    Every method ends its transaction, even after only reading, so that a
    slow provider call afterwards does not hold a pooled connection.
    """

    def __init__(self, session: AsyncSession) -> None:
        """Creates a repository.

        Args:
            session: The session to use for every query.
        """
        self._session = session

    async def get(self, model_name: str) -> models.ModelPricing | None:
        """Finds one model.

        Args:
            model_name: The registered name.

        Returns:
            The model, or ``None`` if it is not registered.
        """
        model = await self._session.get(models.ModelPricing, model_name)
        await self._session.commit()
        return model
