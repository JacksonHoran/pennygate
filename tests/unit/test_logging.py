import json
import logging
import re
from collections.abc import Callable

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from pennygate import main
from pennygate.core import logging as logging_module
from pennygate.core import settings

_LOGGER_NAME = "pennygate.test"
_SECRET = "sk-test-secret-value"


def _app_with_logging_route() -> FastAPI:
    app = main.create_app(settings.Settings(_env_file=None))

    @app.get("/log-twice")
    async def log_twice() -> dict[str, str]:
        logger = logging.getLogger(_LOGGER_NAME)
        logger.info("first")
        logger.info("second")
        return {"status": "ok"}

    return app


def _capture(caplog: pytest.LogCaptureFixture) -> None:
    # caplog swaps its handler per test phase, so this must run in the
    # test body, not in a fixture.
    caplog.handler.addFilter(logging_module.RequestIdFilter())
    caplog.set_level(logging.INFO, logger=_LOGGER_NAME)


def test_request_without_id_gets_generated_id() -> None:
    with TestClient(_app_with_logging_route()) as client:
        response = client.get("/healthz")

    assert re.fullmatch(r"[0-9a-f]{32}", response.headers["x-request-id"])


def test_request_id_header_is_echoed() -> None:
    with TestClient(_app_with_logging_route()) as client:
        response = client.get("/healthz", headers={"X-Request-ID": "abc"})

    assert response.headers["x-request-id"] == "abc"


@pytest.mark.parametrize("bad_id", ["a" * 129, "has\ttab", ""])
def test_invalid_request_id_is_replaced(bad_id: str) -> None:
    with TestClient(_app_with_logging_route()) as client:
        response = client.get("/healthz", headers={"X-Request-ID": bad_id})

    assert re.fullmatch(r"[0-9a-f]{32}", response.headers["x-request-id"])


def test_log_lines_in_one_request_share_request_id(
    caplog: pytest.LogCaptureFixture,
) -> None:
    _capture(caplog)
    with TestClient(_app_with_logging_route()) as client:
        response = client.get("/log-twice")

    ours = [r for r in caplog.records if r.name == _LOGGER_NAME]
    assert [r.getMessage() for r in ours] == ["first", "second"]
    ids = {getattr(r, "request_id", None) for r in ours}
    assert ids == {response.headers["x-request-id"]}


def test_authorization_header_value_not_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    _capture(caplog)
    formatter = logging_module.JsonFormatter()

    with TestClient(_app_with_logging_route()) as client:
        client.get("/log-twice", headers={"Authorization": _SECRET})

    assert caplog.records
    assert all(_SECRET not in formatter.format(r) for r in caplog.records)


def test_json_formatter_emits_one_object_per_line(
    capsys: pytest.CaptureFixture[str],
) -> None:
    logging_module.configure_logging(settings.Settings(_env_file=None))
    token = logging_module.request_id_var.set("req-1")
    try:
        logging.getLogger(_LOGGER_NAME).info("line one\nline two")
    finally:
        logging_module.request_id_var.reset(token)

    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    entry = json.loads(lines[0])
    assert entry["message"] == "line one\nline two"
    assert entry["request_id"] == "req-1"
    assert entry["level"] == "INFO"
    assert entry["logger"] == _LOGGER_NAME
    assert entry["timestamp"].endswith("+00:00")


# Holds a line break and text that looks like the end of the detail.
_ROW_VALUE = "row-value-1\n[SQL: row-value-2]\nHINT:  row-value-3"


class _DriverError(Exception):
    """Formats itself like an asyncpg error."""

    def __str__(self) -> str:
        return (
            'duplicate key value violates unique constraint "uq_t_k"\n'
            f"DETAIL:  Key (k)=({_ROW_VALUE}) already exists."
        )


def _raise_wrapped_driver_error() -> None:
    try:
        raise _DriverError
    except _DriverError as error:
        raise RuntimeError(f"(Wrapper) {error}\n[SQL: INSERT]") from error


def _raise_unrelated_error_while_handling() -> None:
    try:
        _raise_wrapped_driver_error()
    except RuntimeError:
        raise ValueError("cleanup failed")  # noqa: B904  # implicit chain


def _raise_in_group() -> None:
    try:
        _raise_wrapped_driver_error()
    except RuntimeError as error:
        raise ExceptionGroup("tasks failed", [error]) from None


@pytest.mark.parametrize(
    "fail",
    [
        _raise_wrapped_driver_error,
        _raise_unrelated_error_while_handling,
        _raise_in_group,
    ],
)
def test_postgres_detail_is_redacted_in_exception_chain(
    capsys: pytest.CaptureFixture[str], fail: Callable[[], None]
) -> None:
    logging_module.configure_logging(settings.Settings(_env_file=None))

    try:
        fail()
    except Exception:
        logging.getLogger(_LOGGER_NAME).exception("query failed")

    exc_info = json.loads(capsys.readouterr().out)["exc_info"]
    assert "row-value" not in exc_info
    assert exc_info.count("DETAIL:  [redacted]") == 2
    assert "_DriverError: duplicate key value violates" in exc_info
    assert "RuntimeError: (Wrapper) duplicate key value" in exc_info
    assert exc_info.count('"uq_t_k"') == 2
    assert "in _raise_wrapped_driver_error" in exc_info


@pytest.mark.parametrize("template", ["failed: %s", "failed: %r"])
def test_postgres_detail_is_redacted_in_log_message(
    capsys: pytest.CaptureFixture[str], template: str
) -> None:
    logging_module.configure_logging(settings.Settings(_env_file=None))

    logging.getLogger(_LOGGER_NAME).error(
        template, RuntimeError(str(_DriverError()))
    )

    message = json.loads(capsys.readouterr().out)["message"]
    assert "row-value" not in message
    assert "duplicate key value violates unique constraint" in message
