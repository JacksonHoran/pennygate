import decimal

import pytest

from pennygate.core import errors
from pennygate.db import models
from pennygate.repositories import model_pricing
from pennygate.services import routing

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class _FakeRegistry(model_pricing.ModelPricingRepository):
    def __init__(self) -> None:
        self._models = {
            name: models.ModelPricing(
                model_name=name,
                provider=provider,
                input_cost_per_1m_tokens=decimal.Decimal("0.15"),
                output_cost_per_1m_tokens=decimal.Decimal("0.60"),
                max_output_tokens=1000,
            )
            for name, provider in [("small", "openai"), ("large", "anthropic")]
        }

    async def get(self, model_name: str) -> models.ModelPricing | None:
        return self._models.get(model_name)


@pytest.fixture
def service() -> routing.RoutingService:
    return routing.RoutingService(_FakeRegistry())


def _key(*allowed_models: str) -> models.VirtualKey:
    return models.VirtualKey(
        team_id="team-a", allowed_models=list(allowed_models)
    )


@pytest.mark.parametrize("allowed", [(), ("large",), ("small", "large")])
async def test_allowed_model_resolves_to_its_provider_and_prices(
    service: routing.RoutingService, allowed: tuple[str, ...]
) -> None:
    route = await service.resolve(_key(*allowed), "large")

    assert route == routing.Route(
        model_name="large",
        provider="anthropic",
        input_cost_per_1m_tokens=decimal.Decimal("0.15"),
        output_cost_per_1m_tokens=decimal.Decimal("0.60"),
    )


@pytest.mark.parametrize("allowed", [(), ("unknown",)])
async def test_unknown_model_is_an_invalid_request(
    service: routing.RoutingService, allowed: tuple[str, ...]
) -> None:
    with pytest.raises(errors.InvalidRequestError, match="unknown"):
        await service.resolve(_key(*allowed), "unknown")


# The same error for both, so that a limited key cannot find out which other
# models are registered.
@pytest.mark.parametrize("model_name", ["large", "unknown"])
async def test_model_that_is_not_allowed_is_denied_even_if_unregistered(
    service: routing.RoutingService, model_name: str
) -> None:
    with pytest.raises(errors.PermissionDeniedError, match=model_name):
        await service.resolve(_key("small"), model_name)
