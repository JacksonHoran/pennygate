"""Unit tests for domain error hierarchy and FastAPI exception handlers."""

import logging
import typing

import pydantic
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from pennygate import main
from pennygate.api.errors import register_exception_handlers
from pennygate.core import logging as logging_module
from pennygate.core import settings
from pennygate.core.errors import AuthenticationError
from pennygate.core.errors import BudgetExceededError
from pennygate.core.errors import InvalidRequestError
from pennygate.core.errors import NotFoundError
from pennygate.core.errors import PennyGateError
from pennygate.core.errors import PermissionDeniedError
from pennygate.core.errors import RateLimitError
from pennygate.core.errors import UpstreamError


@pytest.mark.parametrize(
    ("exc_cls", "expected_status", "expected_code"),
    [
        (InvalidRequestError, 400, "invalid_request"),
        (AuthenticationError, 401, "authentication_failed"),
        (BudgetExceededError, 402, "budget_exceeded"),
        (PermissionDeniedError, 403, "permission_denied"),
        (NotFoundError, 404, "not_found"),
        (RateLimitError, 429, "rate_limited"),
        (UpstreamError, 502, "upstream_error"),
    ],
)
def test_domain_error_handler(
    exc_cls: type[PennyGateError], expected_status: int, expected_code: str
) -> None:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/boom")
    def boom() -> None:
        raise exc_cls("something went wrong")

    client = TestClient(app, raise_server_exceptions=False)
    res = client.get("/boom")

    assert res.status_code == expected_status
    assert res.json() == {
        "error": {"code": expected_code, "message": "something went wrong"}
    }


def test_unhandled_runtime_error_hides_details() -> None:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/crash")
    def crash() -> None:
        raise RuntimeError("secret detail")

    client = TestClient(app, raise_server_exceptions=False)
    res = client.get("/crash")

    assert res.status_code == 500
    assert res.json() == {
        "error": {"code": "internal_error", "message": "Internal server error"}
    }
    assert "secret detail" not in res.text


def test_validation_error_returns_400_invalid_request() -> None:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/items/{item_id}")
    def read_item(item_id: int) -> dict[str, int]:
        return {"item_id": item_id}

    client = TestClient(app, raise_server_exceptions=False)
    res = client.get("/items/not-an-int")

    assert res.status_code == 400
    assert res.json()["error"]["code"] == "invalid_request"


class _TextBlock(pydantic.BaseModel):
    type: typing.Literal["text"]
    text: str


class _ImageBlock(pydantic.BaseModel):
    type: typing.Literal["image"]
    url: str


class _Body(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")

    n: int = 1
    limit: int = 1
    numbers: list[int] = []
    block: (
        typing.Annotated[
            _TextBlock | _ImageBlock, pydantic.Field(discriminator="type")
        ]
        | None
    ) = None


def _client_with_body_endpoint() -> TestClient:
    app = main.create_app(settings.Settings(_env_file=None))

    @app.post("/body")
    def body(body: _Body) -> None:
        pass

    return TestClient(app, raise_server_exceptions=False)


def test_validation_error_names_field_without_path_or_input() -> None:
    res = _client_with_body_endpoint().post("/body", json={"n": "my prompt"})

    assert res.status_code == 400
    # The exact message also proves that no file path or input is in it.
    assert res.json() == {
        "error": {
            "code": "invalid_request",
            "message": (
                "body.n: Input should be a valid integer, "
                "unable to parse string as an integer"
            ),
        }
    }


def test_validation_error_reports_every_invalid_field() -> None:
    res = _client_with_body_endpoint().post(
        "/body", json={"n": "one", "limit": "two"}
    )

    message = res.json()["error"]["message"]
    assert [part.split(":")[0] for part in message.split("; ")] == [
        "body.n",
        "body.limit",
    ]


def test_validation_error_logs_one_line_without_input(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.handler.addFilter(logging_module.RequestIdFilter())
    client = _client_with_body_endpoint()

    with caplog.at_level(logging.INFO, logger="pennygate.api.errors"):
        client.post(
            "/body",
            json={"n": "my prompt", "limit": "my prompt"},
            headers={"X-Request-ID": "req-400"},
        )

    logged = [r for r in caplog.records if r.name == "pennygate.api.errors"]
    assert len(logged) == 1
    assert logged[0].levelno == logging.INFO
    assert getattr(logged[0], "request_id", None) == "req-400"
    assert "body.n (int_parsing): Input should be" in logged[0].getMessage()
    assert "body.limit (int_parsing)" in logged[0].getMessage()
    assert "my prompt" not in logged[0].getMessage()


def test_unknown_union_tag_is_not_repeated(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = _client_with_body_endpoint()

    with caplog.at_level(logging.INFO, logger="pennygate.api.errors"):
        res = client.post("/body", json={"block": {"type": "my prompt"}})

    assert res.status_code == 400
    assert res.json()["error"]["message"] == (
        "body.block: Input tag does not match any of the expected tags"
    )
    logged = [r for r in caplog.records if r.name == "pennygate.api.errors"]
    assert len(logged) == 1
    assert "body.block (union_tag_invalid)" in logged[0].getMessage()
    assert "my prompt" not in logged[0].getMessage()


def test_unknown_field_is_named_in_the_response_but_not_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = _client_with_body_endpoint()

    with caplog.at_level(logging.INFO, logger="pennygate.api.errors"):
        res = client.post("/body", json={"my prompt": 1})

    assert res.json()["error"]["message"] == (
        "body.my prompt: Extra inputs are not permitted"
    )
    logged = [r for r in caplog.records if r.name == "pennygate.api.errors"]
    assert len(logged) == 1
    assert "body.[unknown field] (extra_forbidden)" in logged[0].getMessage()
    assert "my prompt" not in logged[0].getMessage()


def test_long_field_name_is_cut_short() -> None:
    res = _client_with_body_endpoint().post("/body", json={"k" * 1000: 1})

    location = "body." + "k" * 95
    assert res.json()["error"]["message"] == (
        f"{location}...: Extra inputs are not permitted"
    )


def test_only_the_first_validation_errors_are_reported(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = _client_with_body_endpoint()

    with caplog.at_level(logging.INFO, logger="pennygate.api.errors"):
        res = client.post("/body", json={"numbers": ["x"] * 12})

    logged = [r for r in caplog.records if r.name == "pennygate.api.errors"]
    assert len(logged) == 1
    for text in (res.json()["error"]["message"], logged[0].getMessage()):
        assert text.count("body.numbers.") == 10
        assert text.endswith("; and 2 more")


def test_unknown_path_returns_not_found_envelope() -> None:
    app = main.create_app(settings.Settings(_env_file=None))

    client = TestClient(app, raise_server_exceptions=False)
    res = client.get("/no-such-path")

    assert res.status_code == 404
    assert res.json() == {
        "error": {"code": "not_found", "message": "Not Found"}
    }


def test_wrong_method_returns_envelope_and_allow_header() -> None:
    app = main.create_app(settings.Settings(_env_file=None))

    client = TestClient(app, raise_server_exceptions=False)
    res = client.post("/healthz")

    assert res.status_code == 405
    assert res.headers["allow"] == "GET"
    assert res.json() == {
        "error": {
            "code": "method_not_allowed",
            "message": "Method Not Allowed",
        }
    }


def test_create_app_renders_domain_errors() -> None:
    app = main.create_app(settings.Settings(_env_file=None))

    @app.get("/limited")
    def limited() -> None:
        raise RateLimitError("slow down")

    client = TestClient(app, raise_server_exceptions=False)
    res = client.get("/limited")

    assert res.status_code == 429
    assert res.json() == {
        "error": {"code": "rate_limited", "message": "slow down"}
    }


def test_unhandled_error_keeps_request_id(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.handler.addFilter(logging_module.RequestIdFilter())
    app = main.create_app(settings.Settings(_env_file=None))

    @app.get("/crash")
    def crash() -> None:
        raise RuntimeError("secret detail")

    client = TestClient(app, raise_server_exceptions=False)
    res = client.get("/crash", headers={"X-Request-ID": "req-500"})

    assert res.status_code == 500
    assert res.headers["x-request-id"] == "req-500"
    logged = [r for r in caplog.records if r.name == "pennygate.api.errors"]
    assert [getattr(r, "request_id", None) for r in logged] == ["req-500"]


def test_base_domain_error_hides_message_and_logs_it(
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = main.create_app(settings.Settings(_env_file=None))

    @app.get("/base")
    def base() -> None:
        raise PennyGateError("db failed: postgresql://user:pass@db")

    client = TestClient(app, raise_server_exceptions=False)
    res = client.get("/base")

    assert res.status_code == 500
    assert res.json() == {
        "error": {"code": "internal_error", "message": "Internal server error"}
    }
    logged = [r for r in caplog.records if r.name == "pennygate.api.errors"]
    assert len(logged) == 1
    assert isinstance(logged[0].exc_info, tuple)
    assert "user:pass" in str(logged[0].exc_info[1])
