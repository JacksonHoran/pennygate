import json
import logging
import re
from collections.abc import Callable
from collections.abc import Iterator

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


@pytest.mark.parametrize("name", ["httpx", "httpcore.http11"])
def test_http_client_logs_only_warnings_at_any_log_level(name: str) -> None:
    logging_module.configure_logging(
        settings.Settings(_env_file=None, log_level="DEBUG")
    )

    logger = logging.getLogger(name)
    assert not logger.isEnabledFor(logging.INFO)
    assert logger.isEnabledFor(logging.WARNING)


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


def _access_log_entry(
    capsys: pytest.CaptureFixture[str],
    path: str,
    status: int = 200,
) -> dict[str, object]:
    logging_module.configure_logging(settings.Settings(_env_file=None))
    logging.getLogger("uvicorn.access").info(
        '%s - "%s %s HTTP/%s" %d',
        "203.0.113.7:52134",
        "GET",
        path,
        "1.1",
        status,
    )
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    entry = json.loads(lines[0])
    assert isinstance(entry, dict)
    return entry


def test_access_log_redacts_query_string_with_key(
    capsys: pytest.CaptureFixture[str],
) -> None:
    entry = _access_log_entry(capsys, f"/v1/chat/completions?key={_SECRET}")

    assert entry["message"] == (
        '203.0.113.7:52134 - "GET /v1/chat/completions?[redacted] HTTP/1.1" 200'
    )
    assert _SECRET not in json.dumps(entry)


@pytest.mark.parametrize(
    "path",
    [
        f"/v1/responses?q=a<b&key={_SECRET}",
        f"/v1/responses?label=''&key={_SECRET}",
        f"/v1/responses?alt=sse?key={_SECRET}",
    ],
)
def test_access_log_drops_query_string_whatever_its_shape(
    capsys: pytest.CaptureFixture[str], path: str
) -> None:
    entry = _access_log_entry(capsys, path)

    assert entry["message"] == (
        '203.0.113.7:52134 - "GET /v1/responses?[redacted] HTTP/1.1" 200'
    )
    assert _SECRET not in json.dumps(entry)


def test_access_log_drops_ordinary_query_parameters_too(
    capsys: pytest.CaptureFixture[str],
) -> None:
    entry = _access_log_entry(
        capsys, "/v1/chat/completions?model=gemini-2.5-flash&alt=sse"
    )

    assert entry["message"] == (
        '203.0.113.7:52134 - "GET /v1/chat/completions?[redacted] HTTP/1.1" 200'
    )


def test_access_log_redaction_keeps_path_and_status_code(
    capsys: pytest.CaptureFixture[str],
) -> None:
    entry = _access_log_entry(
        capsys, f"/v1/chat/completions?key={_SECRET}", status=401
    )

    assert entry["message"] == (
        '203.0.113.7:52134 - "GET /v1/chat/completions?[redacted] HTTP/1.1" 401'
    )
    assert _SECRET not in json.dumps(entry)


def test_uvicorn_error_websocket_log_drops_query_string(
    capsys: pytest.CaptureFixture[str],
) -> None:
    logging_module.configure_logging(settings.Settings(_env_file=None))
    logging.getLogger("uvicorn.error").info(
        '%s - "WebSocket %s" [accepted]',
        "203.0.113.7:52134",
        f"/ws/events?key={_SECRET}",
    )

    message = json.loads(capsys.readouterr().out)["message"]
    assert message == (
        '203.0.113.7:52134 - "WebSocket /ws/events?[redacted]" [accepted]'
    )
    assert _SECRET not in message


def test_uvicorn_logger_itself_drops_query_string(
    capsys: pytest.CaptureFixture[str],
) -> None:
    logging_module.configure_logging(settings.Settings(_env_file=None))
    logging.getLogger("uvicorn").info("GET /v1/models?key=%s", _SECRET)

    message = json.loads(capsys.readouterr().out)["message"]
    assert message == "GET /v1/models?[redacted]"
    assert _SECRET not in message


def test_other_loggers_keep_their_query_strings(
    capsys: pytest.CaptureFixture[str],
) -> None:
    logging_module.configure_logging(settings.Settings(_env_file=None))
    logging.getLogger(_LOGGER_NAME).info("GET /v1/responses?key=%s", _SECRET)

    message = json.loads(capsys.readouterr().out)["message"]
    assert message == f"GET /v1/responses?key={_SECRET}"


def test_uvicorn_asgi_logger_stays_at_info_at_any_log_level() -> None:
    logging_module.configure_logging(
        settings.Settings(_env_file=None, log_level="DEBUG")
    )

    logger = logging.getLogger("uvicorn.asgi")
    assert logger.level == logging.INFO
    assert not logger.isEnabledFor(logging.DEBUG)
    assert logger.isEnabledFor(logging.INFO)


_UVICORN_TRACE = 5


@pytest.fixture
def uvicorn_error_logger() -> Iterator[logging.Logger]:
    logger = logging.getLogger("uvicorn.error")
    original_level = logger.level
    try:
        yield logger
    finally:
        logger.setLevel(original_level)


def _configure_debug_logging() -> None:
    logging_module.configure_logging(
        settings.Settings(_env_file=None, log_level="DEBUG")
    )


@pytest.mark.parametrize("level", [logging.DEBUG, _UVICORN_TRACE])
def test_uvicorn_error_websocket_headers_not_logged_at_debug_levels(
    capsys: pytest.CaptureFixture[str],
    uvicorn_error_logger: logging.Logger,
    level: int,
) -> None:
    uvicorn_error_logger.setLevel(level)
    _configure_debug_logging()

    uvicorn_error_logger.debug("< %s: %s", "x-api-key", _SECRET)

    out = capsys.readouterr().out
    assert _SECRET not in out
    assert out == ""
    assert uvicorn_error_logger.level == logging.INFO


def test_uvicorn_error_still_logs_info_records(
    capsys: pytest.CaptureFixture[str],
    uvicorn_error_logger: logging.Logger,
) -> None:
    uvicorn_error_logger.setLevel(logging.DEBUG)
    _configure_debug_logging()

    uvicorn_error_logger.info("Uvicorn running on http://127.0.0.1:8000")

    entry = json.loads(capsys.readouterr().out)
    assert entry["logger"] == "uvicorn.error"
    assert entry["level"] == "INFO"
    assert entry["message"] == "Uvicorn running on http://127.0.0.1:8000"


def test_uvicorn_error_keeps_a_stricter_level(
    uvicorn_error_logger: logging.Logger,
) -> None:
    uvicorn_error_logger.setLevel(logging.WARNING)

    _configure_debug_logging()

    assert uvicorn_error_logger.level == logging.WARNING


def test_uvicorn_error_without_a_level_is_raised_to_info(
    uvicorn_error_logger: logging.Logger,
) -> None:
    uvicorn_error_logger.setLevel(logging.NOTSET)

    _configure_debug_logging()

    assert uvicorn_error_logger.level == logging.INFO


# Holds a line break and text that looks like the end of the detail.
_ROW_VALUE = "row-value-1\n[SQL: row-value-2]\nHINT:  row-value-3"


class _DriverError(Exception):
    """Formats itself like an asyncpg error."""

    def __init__(self, value: str = _ROW_VALUE) -> None:
        self._value = value

    def __str__(self) -> str:
        return (
            'duplicate key value violates unique constraint "uq_t_k"\n'
            f"DETAIL:  Key (k)=({self._value}) already exists."
        )


class _UnprintableError(Exception):
    def __str__(self) -> str:
        raise ValueError("cannot be printed")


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


def _logged_exc_info(
    capsys: pytest.CaptureFixture[str], error: Exception
) -> str:
    logging_module.configure_logging(settings.Settings(_env_file=None))
    logging.getLogger(_LOGGER_NAME).error("query failed", exc_info=error)
    exc_info = json.loads(capsys.readouterr().out)["exc_info"]
    assert isinstance(exc_info, str)
    return exc_info


@pytest.mark.parametrize(
    "line_break", ["\n", "\r\n", "\r", "\v", "\x85", "\u2028"]
)
def test_postgres_detail_with_any_line_break_is_redacted_in_group(
    capsys: pytest.CaptureFixture[str], line_break: str
) -> None:
    error = _DriverError(f"row-value-1{line_break}{line_break}row-value-2")

    exc_info = _logged_exc_info(capsys, ExceptionGroup("failed", [error]))

    assert "row-value" not in exc_info
    assert "DETAIL:  [redacted]" in exc_info


@pytest.mark.parametrize("longer_first", [True, False])
def test_postgres_detail_that_starts_with_another_is_redacted(
    capsys: pytest.CaptureFixture[str], longer_first: bool
) -> None:
    shorter = _DriverError("a")
    longer = _DriverError("a) already exists.row-value")
    assert str(longer).startswith(str(shorter))
    errors = [longer, shorter] if longer_first else [shorter, longer]

    exc_info = _logged_exc_info(capsys, ExceptionGroup("failed", errors))

    assert "row-value" not in exc_info
    assert exc_info.count("DETAIL:  [redacted]") == 2


def test_exception_that_cannot_be_printed_is_still_logged(
    capsys: pytest.CaptureFixture[str],
) -> None:
    error = _UnprintableError()
    error.__cause__ = _DriverError()

    exc_info = _logged_exc_info(capsys, error)

    assert "_UnprintableError: <exception str() failed>" in exc_info
    assert "DETAIL:  [redacted]" in exc_info
    assert "row-value" not in exc_info
