"""Structured JSON logging with a request ID on every line."""

import contextvars
import datetime
import json
import logging
import sys
import typing

from pennygate.core import settings as settings_module

request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "request_id", default=None
)

# Uvicorn installs its own plain-text handlers on these loggers before the
# app factory runs. Routing them through the root handler keeps every line
# JSON.
_UVICORN_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")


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
    """Formats each record as one JSON object on a single line."""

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
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", None),
        }
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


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
