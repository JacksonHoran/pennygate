"""Structured JSON logging with a request ID on every line."""

import contextvars
import datetime
import json
import logging
import re
import sys
import types
import typing
from collections.abc import Iterator

from pennygate.core import settings as settings_module

request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "request_id", default=None
)

# Uvicorn installs its own plain-text handlers on these loggers before the
# app factory runs. Routing them through the root handler keeps every line
# JSON.
_UVICORN_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")

# Below WARNING, these log the text and headers that a provider sends with its
# status code. A provider can quote PennyGate's API key there.
_HTTP_CLIENT_LOGGERS = ("httpx", "httpcore")


# Starts the part of a PostgreSQL error that quotes row values.
_DETAIL = "DETAIL:  "
_REDACTED_DETAIL = f"{_DETAIL}[redacted]"

# Uvicorn logs the request target, including any query string, in its access
# and error lines. A query string can carry an API key, and guessing every
# shape a URL can take is unreliable, so for uvicorn's loggers the whole
# query string is replaced with ``[redacted]``.
_UVICORN_QUERY_STRING = re.compile(r'\?[^\s"]*')
_REDACTED_QUERY_STRING = "?[redacted]"


def _is_uvicorn_logger(name: str) -> bool:
    """Returns whether ``name`` is uvicorn's logger or one of its children."""
    return name == "uvicorn" or name.startswith("uvicorn.")


type _ExcInfo = (
    tuple[type[BaseException], BaseException, types.TracebackType | None]
    | tuple[None, None, None]
)


def _related_exceptions(
    error: BaseException | None,
) -> Iterator[BaseException]:
    """Yields an exception and every exception its traceback can show."""
    pending = [error]
    seen: set[int] = set()
    while pending:
        current = pending.pop()
        if current is None or id(current) in seen:
            continue
        seen.add(id(current))
        yield current
        pending += [current.__cause__, current.__context__]
        if isinstance(current, BaseExceptionGroup):
            pending += current.exceptions


class RequestIdFilter(logging.Filter):
    """Adds the current request ID to each record as ``request_id``."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Sets ``record.request_id`` from the request context.

        Args:
            record: The record being emitted.

        Returns:
            Always True; this filter only annotates records.
        """
        record.request_id = request_id_var.get()
        return True


class JsonFormatter(logging.Formatter):
    """Formats each record as one JSON object on a single line.

    PostgreSQL quotes row values in the ``DETAIL`` line of its errors. Those
    values can be key hashes or prompt text, so they are redacted. A value
    can hold line breaks or look like the text that follows it, so the rest
    of that error's message is dropped too, including any hint and SQL.
    Uvicorn's access and error lines include the request target, whose
    query string can carry an API key; for those loggers the whole query
    string is replaced with ``[redacted]``.
    """

    def format(self, record: logging.LogRecord) -> str:
        """Renders a record as JSON.

        Args:
            record: The record to render.

        Returns:
            A JSON object with ``timestamp``, ``level``, ``logger``,
            ``message`` and ``request_id``, plus ``exc_info`` when the
            record carries an exception.
        """
        timestamp = datetime.datetime.fromtimestamp(
            record.created, tz=datetime.UTC
        )
        payload: dict[str, object] = {
            "timestamp": timestamp.isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": self._redact_message(record),
            "request_id": getattr(record, "request_id", None),
        }
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)

    def formatException(self, ei: _ExcInfo) -> str:  # noqa: N802  # stdlib name
        """Renders a traceback without PostgreSQL's error details.

        Args:
            ei: The exception info of the record.

        Returns:
            The traceback, including chained exceptions.
        """
        text = super().formatException(ei)
        details: list[str] = []
        for error in _related_exceptions(ei[1]):
            try:
                message = str(error)
            except Exception:
                # The traceback shows a placeholder instead of this message,
                # so there is nothing to redact.
                continue
            _, found, detail = message.partition(_DETAIL)
            if found:
                details.append(found + detail)
        # Longest first: a detail can be the start of a longer one, which
        # would no longer match once its start was replaced.
        for detail in sorted(details, key=len, reverse=True):
            # Tracebacks of exception groups indent every line, and treat the
            # same characters as line breaks as splitlines() does.
            pattern = r"[ |]*".join(
                re.escape(line) for line in detail.splitlines(keepends=True)
            )
            text = re.sub(pattern, _REDACTED_DETAIL, text)
        return text

    @staticmethod
    def _redact_message(record: logging.LogRecord) -> str:
        message = record.getMessage()
        before, found, _ = message.partition(_DETAIL)
        if found:
            message = before + _REDACTED_DETAIL
        if _is_uvicorn_logger(record.name):
            message = _UVICORN_QUERY_STRING.sub(_REDACTED_QUERY_STRING, message)
        return message


class _PennyGateHandler(logging.StreamHandler[typing.TextIO]):
    """Marks the handler installed by ``configure_logging``.

    The marker type lets repeated calls replace their own handler without
    touching handlers that others (such as pytest) added to the root logger.
    """


def configure_logging(settings: settings_module.Settings) -> None:
    """Sends all log records to stdout as JSON lines.

    Safe to call more than once: each call replaces the handler installed
    by the previous one.

    Args:
        settings: Settings that supply the log level.
    """
    handler = _PennyGateHandler(sys.stdout)
    handler.addFilter(RequestIdFilter())
    handler.setFormatter(JsonFormatter())

    root = logging.getLogger()
    for existing in list(root.handlers):
        if isinstance(existing, _PennyGateHandler):
            root.removeHandler(existing)
    root.addHandler(handler)
    root.setLevel(settings.log_level)

    for name in _UVICORN_LOGGERS:
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers.clear()
        uvicorn_logger.propagate = True

    # At TRACE level uvicorn.asgi logs the raw request target without a "?",
    # so query-string redaction cannot catch it.
    logging.getLogger("uvicorn.asgi").setLevel(logging.INFO)

    # uvicorn hands uvicorn.error to the WebSocket library, which logs every
    # handshake header (such as x-api-key) at DEBUG. INFO keeps those out
    # while startup, shutdown and error lines are still logged.
    uvicorn_error = logging.getLogger("uvicorn.error")
    uvicorn_error.setLevel(max(uvicorn_error.level, logging.INFO))

    for name in _HTTP_CLIENT_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
