"""Request checks and service wiring for the routers."""

import secrets
from collections.abc import Callable
from collections.abc import Coroutine
from typing import Annotated
from typing import Any

from fastapi import Depends
from fastapi import Request
from fastapi import Response
from fastapi.routing import APIRoute
from sqlalchemy.ext.asyncio import AsyncSession

from pennygate.core import errors
from pennygate.core import settings as settings_module
from pennygate.db import session as db_session
from pennygate.repositories import virtual_keys as virtual_keys_repository
from pennygate.services import virtual_keys


def get_virtual_key_service(
    session: Annotated[AsyncSession, Depends(db_session.get_session)],
) -> virtual_keys.VirtualKeyService:
    """Builds the key service for one request.

    Args:
        session: The request's database session.

    Returns:
        The service.
    """
    return virtual_keys.VirtualKeyService(
        virtual_keys_repository.VirtualKeyRepository(session)
    )


def require_admin(request: Request) -> None:
    """Rejects a request that does not have the admin token (ADR 0008).

    Args:
        request: The current request.

    Raises:
        AuthenticationError: The token is missing or wrong, or no admin token
            is configured.
    """
    settings: settings_module.Settings = request.app.state.settings
    scheme, _, sent = request.headers.get("authorization", "").partition(" ")
    if (
        settings.admin_token is None
        or scheme.lower() != "bearer"
        # Constant time, so that response times do not reveal the token.
        # Latin-1 gives back the exact bytes that the caller sent.
        or not secrets.compare_digest(
            sent.encode("latin-1"),
            settings.admin_token.get_secret_value().encode(),
        )
    ):
        raise errors.AuthenticationError("A valid admin token is required")


class AdminRoute(APIRoute):
    """A route that needs the admin token.

    Use it with ``APIRouter(route_class=AdminRoute)``. It is not a ``Depends``
    because FastAPI reads the request body before it runs dependencies, so
    malformed JSON without a token would get ``400`` instead of ``401``.
    """

    def get_route_handler(
        self,
    ) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        """Adds the token check in front of the normal handler.

        Returns:
            The handler that FastAPI calls for each request.
        """
        handler = super().get_route_handler()

        async def check_token_first(request: Request) -> Response:
            require_admin(request)
            return await handler(request)

        return check_token_first
