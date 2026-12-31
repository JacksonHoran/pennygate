import json
import logging
import traceback
from typing import Any

import anyio
import httpx
import pytest
import respx

from pennygate.core import errors
from pennygate.providers import anthropic
from pennygate.schemas import chat

_ANTHROPIC = "https://api.anthropic.com/v1"
_URL = f"{_ANTHROPIC}/messages"
_API_KEY = "sk-ant-upstream-secret"
_MAX_OUTPUT_TOKENS = 4096
_VERSION = "2023-06-01"


def _text(value: str) -> dict[str, Any]:
    return {"type": "text", "text": value}


def _tool_use(tool_use_id: str) -> dict[str, Any]:
    return {
        "type": "tool_use",
        "tool_use_id": tool_use_id,
        "tool_name": "get_weather",
        "arguments": {"city": "Paris"},
    }


def _tool_result(tool_use_id: str, *content: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "tool_result",
        "tool_use_id": tool_use_id,
        "content": list(content),
    }


def _request(**overrides: Any) -> chat.ChatRequest:
    user_turn = {"role": "user", "content": [_text("Hi")]}
    return chat.ChatRequest.model_validate(
        {
            "model": "small-model",
            "messages": [user_turn],
            "max_output_tokens": _MAX_OUTPUT_TOKENS,
            **overrides,
        }
    )


def _reply(
    content: list[dict[str, Any]] | None = None,
    stop_reason: str = "end_turn",
    **overrides: Any,
) -> dict[str, Any]:
    """Returns what Anthropic sends back for a request."""
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "small-model-2026-01-01",
        "content": [_text("Hello")] if content is None else content,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 12, "output_tokens": 3},
        **overrides,
    }


def _reply_tool_use(
    tool_use_id: str = "toolu_1", arguments: Any = None
) -> dict[str, Any]:
    """Returns a reply that asks for one tool call."""
    return {
        "type": "tool_use",
        "id": tool_use_id,
        "name": "get_weather",
        "input": {"city": "Paris"} if arguments is None else arguments,
    }


def _complete(
    request: chat.ChatRequest,
    *,
    base_url: str = _ANTHROPIC,
    api_key: str = _API_KEY,
    follow_redirects: bool = False,
) -> chat.ChatResponse:
    async def run() -> chat.ChatResponse:
        async with httpx.AsyncClient(
            follow_redirects=follow_redirects
        ) as client:
            adapter = anthropic.AnthropicAdapter(
                base_url=base_url,
                api_key=api_key,
                client=client,
            )
            return await adapter.complete(request)

    return anyio.run(run)


def _answer(reply: dict[str, Any]) -> chat.ChatResponse:
    """Returns what the adapter makes of a reply."""
    with respx.mock as router:
        router.post(_URL).respond(json=reply)
        return _complete(_request())


def _sent_body(request: chat.ChatRequest) -> dict[str, Any]:
    with respx.mock as router:
        route = router.post(_URL).respond(json=_reply())
        _complete(request)
        body: dict[str, Any] = json.loads(route.calls.last.request.content)
        return body


def _sent_messages(role: str, *content: dict[str, Any]) -> Any:
    """Returns what one turn of the conversation is translated into."""
    turn = {"role": role, "content": list(content)}
    return _sent_body(_request(messages=[turn]))["messages"]


def test_request_fields_are_translated() -> None:
    schema = {"type": "object", "properties": {"city": {"type": "string"}}}
    request = _request(
        system_prompt="Be brief.",
        tools=[
            {
                "name": "get_weather",
                "description": "Looks up a forecast.",
                "parameters_schema": schema,
            },
            {"name": "ping", "parameters_schema": {}},
        ],
        temperature=0,
        top_p=0.9,
        max_output_tokens=100,
        stop_sequences=["END"],
        end_user_id="user-7",
    )

    assert _sent_body(request) == {
        "model": "small-model",
        "max_tokens": 100,
        "system": "Be brief.",
        "messages": [{"role": "user", "content": [_text("Hi")]}],
        "tools": [
            {
                "name": "get_weather",
                "description": "Looks up a forecast.",
                "input_schema": schema,
            },
            {"name": "ping", "input_schema": {"type": "object"}},
        ],
        "temperature": 0,
        "top_p": 0.9,
        "stop_sequences": ["END"],
        "metadata": {"user_id": "user-7"},
    }


def test_fields_the_client_did_not_send_are_left_out() -> None:
    body = _sent_body(_request())

    assert set(body) == {"model", "max_tokens", "messages"}


def test_tool_schema_without_a_type_is_sent_as_an_object(
    respx_mock: respx.MockRouter,
) -> None:
    schema = {"properties": {"city": {"type": "string"}}}
    request = _request(
        tools=[{"name": "get_weather", "parameters_schema": schema}]
    )
    route = respx_mock.post(_URL).respond(json=_reply())

    _complete(request)

    body = json.loads(route.calls.last.request.content)
    assert body["tools"] == [
        {
            "name": "get_weather",
            "input_schema": {"type": "object", **schema},
        }
    ]
    assert request.tools[0].parameters_schema == schema


def test_tool_schema_with_a_type_is_sent_unchanged() -> None:
    schema = {"type": "array", "items": {"type": "string"}}
    request = _request(
        tools=[{"name": "get_weather", "parameters_schema": schema}]
    )

    assert _sent_body(request)["tools"] == [
        {"name": "get_weather", "input_schema": schema}
    ]


def test_missing_max_output_tokens_is_rejected_without_calling_the_provider(
    respx_mock: respx.MockRouter,
) -> None:
    route = respx_mock.post(_URL).respond(json=_reply())

    with pytest.raises(ValueError, match="max_output_tokens"):
        _complete(_request(max_output_tokens=None))

    assert route.call_count == 0


def test_request_max_output_tokens_is_sent_as_max_tokens() -> None:
    assert _sent_body(_request(max_output_tokens=123))["max_tokens"] == 123


def test_temperature_of_one_is_sent() -> None:
    assert _sent_body(_request(temperature=1))["temperature"] == 1


def test_several_texts_in_a_turn_stay_separate() -> None:
    assert _sent_messages("user", _text("Look:"), _text("Paris?")) == [
        {
            "role": "user",
            "content": [_text("Look:"), _text("Paris?")],
        }
    ]


def test_tool_use_turn_is_translated() -> None:
    assert _sent_messages(
        "assistant", _text("Checking."), _tool_use("call-1")
    ) == [
        {
            "role": "assistant",
            "content": [
                _text("Checking."),
                {
                    "type": "tool_use",
                    "id": "call-1",
                    "name": "get_weather",
                    "input": {"city": "Paris"},
                },
            ],
        }
    ]


def test_tool_results_stay_in_their_user_turn() -> None:
    messages = _sent_messages(
        "user",
        _text("Before"),
        _tool_result("call-1", _text("18C")),
        _tool_result("call-2"),
        _text("After"),
    )

    assert messages == [
        {
            "role": "user",
            "content": [
                _text("Before"),
                {
                    "type": "tool_result",
                    "tool_use_id": "call-1",
                    "content": "18C",
                },
                {
                    "type": "tool_result",
                    "tool_use_id": "call-2",
                    "content": "",
                },
                _text("After"),
            ],
        }
    ]


def test_several_texts_in_a_tool_result_stay_separate() -> None:
    messages = _sent_messages(
        "user", _tool_result("call-1", _text("18C"), _text("Paris"))
    )

    assert messages[0]["content"][0]["content"] == [
        _text("18C"),
        _text("Paris"),
    ]


def test_request_headers_are_sent(
    respx_mock: respx.MockRouter,
) -> None:
    route = respx_mock.post(_URL).respond(json=_reply())

    _complete(_request(), api_key=f" {_API_KEY}\n")

    headers = route.calls.last.request.headers
    assert headers["x-api-key"] == _API_KEY
    assert headers["anthropic-version"] == _VERSION
    assert "authorization" not in headers


def test_a_redirect_is_not_followed_even_by_a_client_that_follows_them(
    respx_mock: respx.MockRouter,
) -> None:
    route = respx_mock.post(_URL).respond(
        307, headers={"Location": "http://api.anthropic.com/v1/messages"}
    )

    with pytest.raises(errors.UpstreamError, match="307"):
        _complete(_request(), follow_redirects=True)

    assert route.call_count == 1


@pytest.mark.parametrize("trailing", ["", "/"])
def test_base_url_with_or_without_a_trailing_slash_is_accepted(
    respx_mock: respx.MockRouter, trailing: str
) -> None:
    route = respx_mock.post(_URL).respond(json=_reply())

    _complete(_request(), base_url=f"{_ANTHROPIC}{trailing}")

    assert route.call_count == 1


@pytest.mark.parametrize(
    "api_key",
    ["", " ", "sk-\nhunter2", "sk-é-hunter2", 'sk-"hunter2', "sk-\\hunter2"],
)
def test_malformed_api_key_is_refused_without_quoting_it(
    api_key: str,
) -> None:
    with pytest.raises(ValueError, match="API key") as error:
        _complete(_request(), api_key=api_key)

    assert "hunter2" not in str(error.value)


@pytest.mark.parametrize(
    "base_url",
    [
        "https://user:hunter2@api.anthropic.com/v1",
        "https://api.anthropic.com/v1?api_key=hunter2",
        "https://api.anthropic.com/v1#hunter2",
    ],
)
def test_base_url_that_can_hold_a_secret_is_refused_without_quoting_it(
    base_url: str,
) -> None:
    with pytest.raises(ValueError, match="base URL") as error:
        _complete(_request(), base_url=base_url)

    assert "hunter2" not in str(error.value)


@pytest.mark.parametrize(
    "base_url",
    [
        "",
        "api.anthropic.com/v1",
        "ftp://api.anthropic.com/v1",
        "https:///v1",
        "https://api.anthropic.com:port/v1",
        "https://[::1/v1",
    ],
)
def test_malformed_base_url_is_refused(base_url: str) -> None:
    with pytest.raises(ValueError, match="base URL"):
        _complete(_request(), base_url=base_url)


def test_api_key_is_refused_for_an_unencrypted_base_url() -> None:
    with pytest.raises(ValueError, match="https"):
        _complete(_request(), base_url="http://api.anthropic.com/v1")


def test_reply_is_translated() -> None:
    assert _answer(_reply()) == chat.ChatResponse(
        candidates=(
            chat.Candidate(
                content=(chat.TextBlock(text="Hello"),),
                stop_reason=chat.StopReason.COMPLETED,
            ),
        ),
        usage=chat.Usage(input_tokens=12, output_tokens=3),
        # The registered name, not the dated one that the provider returned.
        served_model="small-model",
    )


@pytest.mark.parametrize(
    ("stop_reason", "expected"),
    [
        ("end_turn", chat.StopReason.COMPLETED),
        ("max_tokens", chat.StopReason.OUTPUT_LIMIT),
        ("model_context_window_exceeded", chat.StopReason.OUTPUT_LIMIT),
        ("stop_sequence", chat.StopReason.STOP_SEQUENCE),
        ("refusal", chat.StopReason.CONTENT_FILTERED),
    ],
)
def test_stop_reason_is_translated(
    stop_reason: str, expected: chat.StopReason
) -> None:
    response = _answer(_reply(stop_reason=stop_reason))

    assert response.candidates[0].stop_reason == expected


def test_thinking_blocks_are_accepted_and_left_out_of_the_content() -> None:
    reply = _reply(
        [
            {
                "type": "thinking",
                "thinking": "Let me look up the forecast.",
                "signature": "sig-1",
            },
            _text("Hello"),
            {"type": "redacted_thinking", "data": "opaque"},
        ]
    )

    assert _answer(reply).candidates[0] == chat.Candidate(
        content=(chat.TextBlock(text="Hello"),),
        stop_reason=chat.StopReason.COMPLETED,
    )


def test_reply_with_only_thinking_blocks_has_empty_content() -> None:
    reply = _reply(
        [
            {"type": "thinking", "thinking": "Hmm.", "signature": "s"},
            {"type": "redacted_thinking", "data": "opaque"},
        ]
    )

    assert _answer(reply).candidates[0] == chat.Candidate(
        content=(),
        stop_reason=chat.StopReason.COMPLETED,
    )


def test_refusal_discards_partial_text_and_tool_calls() -> None:
    reply = _reply([_text("Here is part of it."), _reply_tool_use()], "refusal")

    response = _answer(reply)

    assert response.candidates[0] == chat.Candidate(
        content=(),
        stop_reason=chat.StopReason.CONTENT_FILTERED,
    )
    assert response.usage == chat.Usage(input_tokens=12, output_tokens=3)


def test_tool_use_in_reply_is_translated() -> None:
    reply = _reply([_text("Checking."), _reply_tool_use()], "tool_use")

    assert _answer(reply).candidates[0] == chat.Candidate(
        content=(
            chat.TextBlock(text="Checking."),
            chat.ToolUseBlock(
                tool_use_id="toolu_1",
                tool_name="get_weather",
                arguments={"city": "Paris"},
            ),
        ),
        stop_reason=chat.StopReason.TOOL_USE,
    )


def test_tool_call_cut_off_by_the_output_limit_is_left_out() -> None:
    reply = _reply([_text("Checking."), _reply_tool_use()], "max_tokens")

    response = _answer(reply)

    assert response.candidates[0] == chat.Candidate(
        content=(chat.TextBlock(text="Checking."),),
        stop_reason=chat.StopReason.OUTPUT_LIMIT,
    )
    assert response.usage == chat.Usage(input_tokens=12, output_tokens=3)


def test_tool_call_is_kept_when_the_limit_was_reached_on_later_text() -> None:
    reply = _reply([_reply_tool_use(), _text("Checking.")], "max_tokens")

    response = _answer(reply)

    assert response.candidates[0].content == (
        chat.ToolUseBlock(
            tool_use_id="toolu_1",
            tool_name="get_weather",
            arguments={"city": "Paris"},
        ),
        chat.TextBlock(text="Checking."),
    )


def test_output_limit_with_only_a_cut_off_tool_call_gives_no_content() -> None:
    reply = _reply([_reply_tool_use()], "max_tokens")

    response = _answer(reply)

    assert response.candidates[0] == chat.Candidate(
        content=(),
        stop_reason=chat.StopReason.OUTPUT_LIMIT,
    )


def test_tool_call_cut_off_by_the_context_window_is_left_out() -> None:
    reply = _reply(
        [_text("Checking."), _reply_tool_use()],
        "model_context_window_exceeded",
    )

    response = _answer(reply)

    assert response.candidates[0] == chat.Candidate(
        content=(chat.TextBlock(text="Checking."),),
        stop_reason=chat.StopReason.OUTPUT_LIMIT,
    )


def test_tool_call_cut_off_with_a_thinking_block_left_out() -> None:
    reply = _reply(
        [
            {"type": "thinking", "thinking": "Hmm.", "signature": "s"},
            _reply_tool_use(),
            {"type": "redacted_thinking", "data": "opaque"},
        ],
        "max_tokens",
    )

    assert _answer(reply).candidates[0] == chat.Candidate(
        content=(),
        stop_reason=chat.StopReason.OUTPUT_LIMIT,
    )


def test_complete_tool_call_is_kept_before_a_cut_off_one() -> None:
    reply = _reply(
        [_reply_tool_use("toolu_1"), _reply_tool_use("toolu_2")],
        "max_tokens",
    )

    response = _answer(reply)

    assert response.candidates[0].content == (
        chat.ToolUseBlock(
            tool_use_id="toolu_1",
            tool_name="get_weather",
            arguments={"city": "Paris"},
        ),
    )


@pytest.mark.parametrize(
    "reply",
    [
        _reply(usage=None),
        {k: v for k, v in _reply().items() if k != "usage"},
    ],
    ids=["null-usage", "missing-usage"],
)
def test_missing_usage_is_reported_as_unknown(
    reply: dict[str, Any],
) -> None:
    assert _answer(reply).usage is None


def test_usage_counts_prompt_cache_tokens_as_input() -> None:
    reply = _reply(
        usage={
            "input_tokens": 12,
            "output_tokens": 3,
            "cache_creation_input_tokens": 5,
            "cache_read_input_tokens": 7,
        }
    )

    assert _answer(reply).usage == chat.Usage(input_tokens=24, output_tokens=3)


@pytest.mark.parametrize(
    ("creation", "read", "expected_input"),
    [(None, None, 12), (None, 7, 19), (5, None, 17)],
)
def test_null_cache_counts_count_as_zero(
    creation: int | None, read: int | None, expected_input: int
) -> None:
    reply = _reply(
        usage={
            "input_tokens": 12,
            "output_tokens": 3,
            "cache_creation_input_tokens": creation,
            "cache_read_input_tokens": read,
        }
    )

    assert _answer(reply).usage == chat.Usage(
        input_tokens=expected_input, output_tokens=3
    )


def test_negative_usage_component_is_rejected(
    respx_mock: respx.MockRouter,
) -> None:
    reply = _reply(
        usage={
            "input_tokens": 100,
            "output_tokens": 3,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": -50,
        }
    )
    respx_mock.post(_URL).respond(json=reply)

    with pytest.raises(errors.UpstreamError, match="not be read"):
        _complete(_request())


def test_more_than_one_candidate_is_rejected_without_calling_the_provider(
    respx_mock: respx.MockRouter,
) -> None:
    route = respx_mock.post(_URL).respond(json=_reply())

    with pytest.raises(errors.InvalidRequestError, match="one candidate"):
        _complete(_request(candidate_count=2))

    assert route.call_count == 0


def test_temperature_above_anthropic_range_is_rejected(
    respx_mock: respx.MockRouter,
) -> None:
    route = respx_mock.post(_URL).respond(json=_reply())

    with pytest.raises(errors.InvalidRequestError, match="temperature"):
        _complete(_request(temperature=1.5))

    assert route.call_count == 0


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (400, errors.InvalidRequestError),
        (404, errors.InvalidRequestError),
        (429, errors.RateLimitError),
        (401, errors.UpstreamError),
        (402, errors.UpstreamError),
        (403, errors.UpstreamError),
        (408, errors.UpstreamError),
        (302, errors.UpstreamError),
        (500, errors.UpstreamError),
        (503, errors.UpstreamError),
        (529, errors.UpstreamError),
    ],
)
def test_error_status_maps_to_domain_error_without_the_api_key(
    respx_mock: respx.MockRouter,
    caplog: pytest.LogCaptureFixture,
    status: int,
    expected: type[errors.PennyGateError],
) -> None:
    caplog.set_level(logging.DEBUG)
    respx_mock.post(_URL).respond(
        status,
        json={
            "type": "error",
            "error": {
                "type": "invalid_request_error",
                "message": f"Problem with {_API_KEY}",
            },
        },
    )

    with pytest.raises(errors.PennyGateError) as error:
        _complete(_request())

    assert type(error.value) is expected
    assert _API_KEY not in str(error.value)
    assert _API_KEY not in caplog.text


def test_overloaded_status_is_an_upstream_error(
    respx_mock: respx.MockRouter,
) -> None:
    respx_mock.post(_URL).respond(
        529,
        json={
            "type": "error",
            "error": {
                "type": "overloaded_error",
                "message": "Overloaded",
            },
        },
    )

    with pytest.raises(errors.UpstreamError, match="529"):
        _complete(_request())


def test_billing_error_is_upstream_error_without_the_provider_text(
    respx_mock: respx.MockRouter,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    respx_mock.post(_URL).respond(
        402,
        json={
            "type": "error",
            "error": {
                "type": "billing_error",
                "message": "Your credit balance is too low",
            },
        },
    )

    with pytest.raises(errors.UpstreamError, match="402") as error:
        _complete(_request())

    assert "credit balance" not in str(error.value)
    assert "credit balance" not in caplog.text
    assert "returned 402" in caplog.text


@pytest.mark.parametrize("status", [401, 403])
def test_text_about_a_refused_key_is_neither_returned_nor_logged(
    respx_mock: respx.MockRouter,
    caplog: pytest.LogCaptureFixture,
    status: int,
) -> None:
    caplog.set_level(logging.DEBUG)
    # Providers can quote part of the key, which blanking it out would miss.
    respx_mock.post(_URL).respond(
        status,
        json={
            "type": "error",
            "error": {
                "type": "authentication_error",
                "message": "Bad key: sk-ant-up***cret",
            },
        },
    )

    with pytest.raises(errors.UpstreamError) as error:
        _complete(_request())

    assert "sk-ant-up" not in str(error.value)
    assert "sk-ant-up" not in caplog.text


@pytest.mark.parametrize("quoted_key", ["sk-ab/cd", "sk-ab\\/cd"])
def test_key_with_a_slash_is_blanked_out_of_a_rejection_reason(
    respx_mock: respx.MockRouter, quoted_key: str
) -> None:
    respx_mock.post(_URL).respond(
        400,
        json={
            "type": "error",
            "error": {
                "type": "invalid_request_error",
                "message": f"Not allowed: {quoted_key}",
            },
        },
    )

    with pytest.raises(errors.InvalidRequestError) as error:
        _complete(_request(), api_key="sk-ab/cd")

    assert str(error.value).endswith("Not allowed: [redacted]")


def test_rejection_reason_is_returned_but_not_logged(
    respx_mock: respx.MockRouter, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    respx_mock.post(_URL).respond(
        400,
        json={
            "type": "error",
            "error": {
                "type": "invalid_request_error",
                "message": "Not allowed: 'my prompt'",
            },
        },
    )

    with pytest.raises(errors.InvalidRequestError, match="'my prompt'"):
        _complete(_request())

    assert "my prompt" not in caplog.text


def test_rejection_without_a_readable_reason_names_the_status(
    respx_mock: respx.MockRouter,
) -> None:
    respx_mock.post(_URL).respond(413, text="<html>Too large</html>")

    with pytest.raises(errors.InvalidRequestError, match="413"):
        _complete(_request())


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (httpx.ConnectTimeout, "timed out"),
        (httpx.ReadTimeout, "timed out"),
        (httpx.ConnectError, "could not be reached"),
    ],
)
def test_failed_connection_maps_to_upstream_error(
    respx_mock: respx.MockRouter,
    failure: type[httpx.RequestError],
    message: str,
) -> None:
    respx_mock.post(_URL).mock(side_effect=failure)

    with pytest.raises(errors.UpstreamError, match=message):
        _complete(_request())


_NO_CONTENT_FIELD = json.dumps(
    {k: v for k, v in _reply().items() if k != "content"}
)
_SURROGATE_INPUT = json.dumps(
    _reply([_reply_tool_use("toolu_1", {"city": "\ud800"})])
)


@pytest.mark.parametrize(
    "content",
    [
        "my answer",
        "{}",
        _NO_CONTENT_FIELD,
        json.dumps(_reply([_text("my answer")], stop_reason="my answer")),
        json.dumps(_reply([{"type": "text", "text": 5}])),
        json.dumps(_reply([{"type": "my answer"}])),
        json.dumps(_reply([_reply_tool_use("toolu_1", "my answer")])),
        _SURROGATE_INPUT,
    ],
    ids=[
        "not-json",
        "no-content-field",
        "no-content",
        "unknown-stop-reason",
        "wrong-text-type",
        "unknown-block-type",
        "input-not-an-object",
        "input-text-not-utf8",
    ],
)
def test_unreadable_reply_maps_to_upstream_error_without_the_answer(
    respx_mock: respx.MockRouter,
    caplog: pytest.LogCaptureFixture,
    content: str,
) -> None:
    caplog.set_level(logging.DEBUG)
    respx_mock.post(_URL).respond(text=content)

    with pytest.raises(errors.UpstreamError, match="not be read") as error:
        _complete(_request())

    shown = "".join(traceback.format_exception(error.value))
    assert "my answer" not in shown
    assert "my answer" not in caplog.text
