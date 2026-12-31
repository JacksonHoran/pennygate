"""Admin API for operators. Every route needs the admin token (ADR 0008)."""

import datetime
import decimal
import uuid
from typing import Annotated

from fastapi import APIRouter
from fastapi import Depends
from fastapi import Response
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field

from pennygate.api import dependencies
from pennygate.services import virtual_keys

router = APIRouter(prefix="/admin", route_class=dependencies.AdminRoute)

# PostgreSQL text cannot hold a null character.
type _Text = Annotated[str, Field(min_length=1, pattern=r"^[^\x00]*$")]
type _Usd = Annotated[
    decimal.Decimal, Field(ge=0, max_digits=12, decimal_places=6)
]
type _KeyService = Annotated[
    virtual_keys.VirtualKeyService,
    Depends(dependencies.get_virtual_key_service),
]


class CreateKeyRequest(BaseModel):
    """Settings for a new key. ``models.VirtualKey`` describes each one."""

    model_config = ConfigDict(extra="forbid")

    name: _Text
    team_id: _Text
    daily_budget_usd: _Usd | None = None
    monthly_budget_usd: _Usd | None = None
    allowed_models: list[_Text] = []
    semantic_cache_enabled: bool = False
    similarity_threshold: Annotated[
        decimal.Decimal, Field(ge=0, le=1, decimal_places=3)
    ] = decimal.Decimal("0.920")
    max_cacheable_temp: Annotated[
        decimal.Decimal, Field(ge=0, le=2, decimal_places=2)
    ] = decimal.Decimal("0.00")
    isolate_cache: bool = False


class KeyResponse(BaseModel):
    """A key as the admin API shows it, without its hash."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    team_id: str
    daily_budget_usd: decimal.Decimal | None
    monthly_budget_usd: decimal.Decimal | None
    allowed_models: list[str]
    semantic_cache_enabled: bool
    similarity_threshold: decimal.Decimal
    max_cacheable_temp: decimal.Decimal
    isolate_cache: bool
    is_active: bool
    created_at: datetime.datetime
    revoked_at: datetime.datetime | None


class CreateKeyResponse(KeyResponse):
    """A new key, in the only response that contains the plain key."""

    key: str


@router.post("/keys", status_code=201)
async def create_key(
    body: CreateKeyRequest, service: _KeyService, response: Response
) -> CreateKeyResponse:
    """Creates a virtual key.

    Args:
        body: The key's settings.
        service: The key service.
        response: Carries the response headers.

    Returns:
        The key's settings, and the plain key, which cannot be read again.
    """
    # The plain key must not stay in a proxy's or client's cache.
    response.headers["Cache-Control"] = "no-store"
    created, plain_key = await service.create(**body.model_dump())
    details = KeyResponse.model_validate(created)
    return CreateKeyResponse(**details.model_dump(), key=plain_key)


@router.get("/keys")
async def list_keys(service: _KeyService) -> list[KeyResponse]:
    """Lists every virtual key, including revoked ones.

    Args:
        service: The key service.

    Returns:
        The keys, oldest first.
    """
    return [KeyResponse.model_validate(key) for key in await service.list()]


@router.delete("/keys/{key_id}", status_code=204)
async def revoke_key(key_id: uuid.UUID, service: _KeyService) -> None:
    """Revokes a virtual key. Revoking it again changes nothing.

    Args:
        key_id: The key's ID.
        service: The key service.
    """
    await service.revoke(key_id)
