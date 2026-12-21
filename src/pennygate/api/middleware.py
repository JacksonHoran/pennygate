"""ASGI middleware."""

import uuid

from starlette.types import ASGIApp
from starlette.types import Message
from starlette.types import Receive
from starlette.types import Scope
from starlette.types import Send

from pennygate.core import logging as logging_module

_HEADER = b"x-request-id"
_MAX_REQUEST_ID_LENGTH = 128


def _is_valid_request_id(value: str) -> bool:
    return (
        0 < len(value) <= _MAX_REQUEST_ID_LENGTH
        and value.isascii()
        and value.isprintable()
    )


class RequestIdMiddleware:
    """Gives every HTTP request an ID for logs and the response header.

    A pure ASGI middleware rather than ``BaseHTTPMiddleware``, so the
    context variable is visible to the handler and to streamed responses.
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
        """Sets the request ID, then calls the wrapped application.

        Uses the client's ``X-Request-ID`` when it is 1 to 128 printable
        ASCII characters, and generates one otherwise.

        Args:
            scope: The ASGI connection scope.
            receive: The ASGI receive channel.
            send: The ASGI send channel.
        """
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = None
        for name, value in scope["headers"]:
            if name == _HEADER:
                candidate = value.decode("latin-1")
                if _is_valid_request_id(candidate):
                    request_id = candidate
                break
        if request_id is None:
            request_id = uuid.uuid4().hex

        async def send_with_request_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() != _HEADER
                ]
                headers.append((_HEADER, request_id.encode("ascii")))
                message["headers"] = headers
            await send(message)

        token = logging_module.request_id_var.set(request_id)
        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            logging_module.request_id_var.reset(token)
