"""FastAPI exception handlers for PennyGate."""

import http
import logging
import typing

from fastapi import FastAPI
from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp
from starlette.types import Message
from starlette.types import Receive
from starlette.types import Scope
from starlette.types import Send

from pennygate.core.errors import PennyGateError

logger = logging.getLogger(__name__)

# A request can hold any number of errors, and field names of any length.
_MAX_ERRORS = 10
_MAX_LOCATION_LENGTH = 100


def _internal_error_response() -> JSONResponse:
    return JSONResponse(
        status_code=500,
        content={
            "error": {
                "code": "internal_error",
                "message": "Internal server error",
            }
        },
    )


def _describe_validation_error(
    error: typing.Mapping[str, typing.Any],
) -> tuple[str, str]:
    """Returns an error's location and message, without the input value."""
    location = ".".join(str(part) for part in error["loc"])
    if len(location) > _MAX_LOCATION_LENGTH:
        location = f"{location[:_MAX_LOCATION_LENGTH]}..."
    if error["type"] == "union_tag_invalid":
        # Pydantic's own message for this type repeats the tag it was sent.
        return location, "Input tag does not match any of the expected tags"
    return location, error["msg"]


def register_exception_handlers(app: FastAPI) -> None:
    """Register domain, validation, HTTP, and fallback exception handlers.

    Args:
        app: The FastAPI application instance.
    """

    @app.exception_handler(PennyGateError)
    async def pennygate_error_handler(
        request: Request, exc: PennyGateError
    ) -> JSONResponse:
        if exc.status_code == 500:
            logger.error("Unhandled domain error", exc_info=exc)
            return _internal_error_response()
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": exc.code, "message": exc.message}},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        # Only location, type and message: `input` and `ctx` can hold prompt
        # text, and str(exc) also includes the endpoint's file path.
        response_parts = []
        log_parts = []
        errors = exc.errors()
        for error in errors[:_MAX_ERRORS]:
            location, message = _describe_validation_error(error)
            response_parts.append(f"{location}: {message}")
            if error["type"] == "extra_forbidden":
                # The caller chose this name, so it could be prompt text.
                parents = [str(part) for part in error["loc"][:-1]]
                location = ".".join([*parents, "[unknown field]"])
            log_parts.append(f"{location} ({error['type']}): {message}")
        if len(errors) > _MAX_ERRORS:
            more = f"and {len(errors) - _MAX_ERRORS} more"
            response_parts.append(more)
            log_parts.append(more)
        logger.info("Invalid request: %s", "; ".join(log_parts))
        return JSONResponse(
            status_code=400,
            content={
                "error": {
                    "code": "invalid_request",
                    "message": "; ".join(response_parts),
                }
            },
        )

    # Starlette's class, not FastAPI's subclass: the router raises it for
    # unknown paths and wrong methods.
    @app.exception_handler(HTTPException)
    async def http_exception_handler(
        request: Request, exc: HTTPException
    ) -> JSONResponse:
        code = http.HTTPStatus(exc.status_code).name.lower()
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": code, "message": exc.detail}},
            headers=exc.headers,
        )

    # Not @app.exception_handler(Exception): Starlette runs that handler in
    # ServerErrorMiddleware, outside every user middleware, so the request
    # ID would be gone from both the log line and the response.
    app.add_middleware(UnhandledErrorMiddleware)


class UnhandledErrorMiddleware:
    """Turns unexpected exceptions into a generic 500 response.

    Must sit inside ``RequestIdMiddleware`` so the log line and the
    response both carry the request ID.
    """

    def __init__(self, app: ASGIApp) -> None:
        """Wraps an ASGI application.

        Args:
            app: The next application in the stack.
        """
        self.app = app

    async def __call__(
        self, scope: Scope, receive: Receive, send: Send
    ) -> None:
        """Calls the wrapped app and renders any unexpected exception.

        Args:
            scope: The ASGI connection scope.
            receive: The ASGI receive channel.
            send: The ASGI send channel.

        Raises:
            Exception: Re-raised when the response has already started,
                since a second response cannot be sent.
        """
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        response_started = False

        async def tracking_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, tracking_send)
        except Exception:
            if response_started:
                raise
            logger.exception("Unhandled exception")
            await _internal_error_response()(scope, receive, send)
