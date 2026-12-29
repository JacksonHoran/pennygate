"""Decides which model and provider answer a request (ADR 0007)."""

import dataclasses
import decimal

from pennygate.core import errors
from pennygate.db import models
from pennygate.repositories import model_pricing


@dataclasses.dataclass(frozen=True)
class Route:
    """Where to send a request, and what it costs.

    Attributes:
        model_name: Registered name of the model.
        provider: Provider that serves it.
        input_cost_per_1m_tokens: USD per million input tokens.
        output_cost_per_1m_tokens: USD per million output tokens.
    """

    model_name: str
    provider: str
    input_cost_per_1m_tokens: decimal.Decimal
    output_cost_per_1m_tokens: decimal.Decimal


class RoutingService:
    """Applies the routing rules."""

    def __init__(self, registry: model_pricing.ModelPricingRepository) -> None:
        """Creates the service.

        Args:
            registry: The model registry.
        """
        self._registry = registry

    async def resolve(
        self, virtual_key: models.VirtualKey, model_name: str
    ) -> Route:
        """Finds the route for a request.

        Args:
            virtual_key: The caller's key.
            model_name: The model that the caller asked for.

        Returns:
            The route.

        Raises:
            PermissionDeniedError: The key may not use the model, whether or
                not it is registered.
            InvalidRequestError: The model is not registered.
        """
        allowed = virtual_key.allowed_models
        # Comes before the lookup so that a limited key cannot find out which
        # other models are registered.
        if allowed and model_name not in allowed:
            raise errors.PermissionDeniedError(
                f"This key may not use model '{model_name}'"
            )
        # PostgreSQL rejects a query for text with a null character.
        if "\x00" in model_name:
            raise errors.InvalidRequestError("Unknown model")
        model = await self._registry.get(model_name)
        if model is None:
            raise errors.InvalidRequestError(f"Unknown model '{model_name}'")
        return Route(
            model_name=model.model_name,
            provider=model.provider,
            input_cost_per_1m_tokens=model.input_cost_per_1m_tokens,
            output_cost_per_1m_tokens=model.output_cost_per_1m_tokens,
        )
