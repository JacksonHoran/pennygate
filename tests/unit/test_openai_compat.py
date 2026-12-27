import json
import logging
import traceback
from typing import Any

import anyio
import httpx
import pytest
import respx

from pennygate.core import errors
from pennygate.providers import openai_compat
from pennygate.schemas import chat

_OPENAI = "https://api.openai.com/v1"
_URL = f"{_OPENAI}/chat/completions"
_API_KEY = "sk-upstream-secret"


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
        {"model": "small-model", "messages": [user_turn], **overrides}
    )


def _reply(
    message: dict[str, Any] | None = None,
    finish_reason: str = "stop",
    **overrides: Any,
) -> dict[str, Any]:
    """Returns what OpenAI sends back for a request."""
    choice = {
        "index": 0,
        "message": message or {"role": "assistant", "content": "Hello"},
        "finish_reason": finish_reason,
    }
    return {
        "id": "chatcmpl-1",
        "model": "small-model-2026-01-01",
        "choices": [choice],
        "usage": {
            "prompt_tokens": 12,
            "completion_tokens": 3,
            "total_tokens": 15,
        },
        **overrides,
    }


def _tool_call(arguments: str) -> dict[str, Any]:
    """Returns a message from OpenAI that asks for one tool call."""
    function = {"name": "get_weather", "arguments": arguments}
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {"id": "call-1", "type": "function", "function": function}
        ],
    }


def _complete(
    request: chat.ChatRequest,
    *,
    base_url: str = _OPENAI,
    api_key: str | None = _API_KEY,
) -> chat.ChatResponse:
    async def run() -> chat.ChatResponse:
        async with httpx.AsyncClient() as client:
            adapter = openai_compat.OpenAICompatibleAdapter(
                base_url=base_url, api_key=api_key, client=client
            )
            return await adapter.complete(request)

    return anyio.run(run)


def _answer(reply: dict[str, Any]) -> chat.ChatResponse:
    """Returns what the adapter makes of a reply."""
    with respx.mock as router:
        router.post(_URL).respond(json=reply)
        return _complete(_request())


def _sent_body(request: chat.ChatRequest) -> dict[str, Any]:
    choices = _reply()["choices"] * request.candidate_count
    with respx.mock as router:
        route = router.post(_URL).respond(json=_reply(choices=choices))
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
        candidate_count=2,
        end_user_id="user-7",
    )

    assert _sent_body(request) == {
        "model": "small-model",
        "messages": [
            {"role": "system", "content": "Be brief."},
            {"role": "user", "content": "Hi"},
        ],
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": "get_weather",
                    "description": "Looks up a forecast.",
                    "parameters": schema,
                },
            },
            {
                "type": "function",
                "function": {"name": "ping", "parameters": {}},
            },
        ],
        "temperature": 0,
        "top_p": 0.9,
        "max_completion_tokens": 100,
        "stop": ["END"],
        "n": 2,
        "user": "user-7",
    }


def test_fields_the_client_did_not_send_are_left_out() -> None:
    assert set(_sent_body(_request())) == {"model", "messages"}


def test_several_texts_in_a_turn_stay_separate() -> None:
    assert _sent_messages("user", _text("Look:"), _text("Paris?")) == [
        {"role": "user", "content": [_text("Look:"), _text("Paris?")]}
    ]


def test_tool_calls_are_sent_with_their_arguments_as_json_text() -> None:
    sent_calls = [
        {
            "id": call_id,
            "type": "function",
            "function": {
                "name": "get_weather",
                "arguments": '{"city": "Paris"}',
            },
        }
        for call_id in ("call-1", "call-2")
    ]

    messages = _sent_messages(
        "assistant",
        _text("Checking."),
        _tool_use("call-1"),
        _tool_use("call-2"),
    )

    assert messages == [
        {
            "role": "assistant",
            "content": "Checking.",
            "tool_calls": sent_calls,
        }
    ]


def test_tool_call_without_text_is_sent_without_content() -> None:
    [message] = _sent_messages("assistant", _tool_use("call-1"))

    assert set(message) == {"role", "tool_calls"}


def test_each_tool_result_becomes_its_own_message_in_order() -> None:
    messages = _sent_messages(
        "user",
        _text("Before"),
        _tool_result("call-1", _text("18C")),
        _tool_result("call-2"),
        _text("After"),
    )

    assert messages == [
        {"role": "user", "content": "Before"},
        {"role": "tool", "tool_call_id": "call-1", "content": "18C"},
        {"role": "tool", "tool_call_id": "call-2", "content": ""},
        {"role": "user", "content": "After"},
    ]


def test_api_key_is_sent_without_surrounding_whitespace(
    respx_mock: respx.MockRouter,
) -> None:
    route = respx_mock.post(_URL).respond(json=_reply())

    _complete(_request(), api_key=f" {_API_KEY}\n")

    sent = route.calls.last.request.headers["authorization"]
    assert sent == f"Bearer {_API_KEY}"


@pytest.mark.parametrize("trailing", ["", "/"])
def test_ollama_is_called_at_its_own_url_without_a_key(
    respx_mock: respx.MockRouter, trailing: str
) -> None:
    route = respx_mock.post(
        "http://localhost:11434/v1/chat/completions"
    ).respond(json=_reply())

    _complete(
        _request(),
        base_url=f"http://localhost:11434/v1{trailing}",
        api_key=None,
    )

    assert "authorization" not in route.calls.last.request.headers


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
        "http://user:hunter2@localhost:11434/v1",
        "http://localhost:11434/v1?api_key=hunter2",
        "http://localhost:11434/v1#hunter2",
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
        "localhost:11434/v1",
        "ftp://localhost/v1",
        "http:///v1",
        "http://localhost:port/v1",
        "http://[::1/v1",
    ],
)
def test_malformed_base_url_is_refused(base_url: str) -> None:
    with pytest.raises(ValueError, match="base URL"):
        _complete(_request(), base_url=base_url, api_key=None)


def test_api_key_is_refused_for_an_unencrypted_base_url() -> None:
    with pytest.raises(ValueError, match="https"):
        _complete(_request(), base_url="http://api.openai.com/v1")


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
    ("finish_reason", "expected"),
    [
        ("stop", chat.StopReason.COMPLETED),
        ("length", chat.StopReason.OUTPUT_LIMIT),
        ("content_filter", chat.StopReason.CONTENT_FILTERED),
    ],
)
def test_finish_reason_is_translated(
    finish_reason: str, expected: chat.StopReason
) -> None:
    response = _answer(_reply(finish_reason=finish_reason))

    assert response.candidates[0].stop_reason == expected


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [('{"city": "Paris"}', {"city": "Paris"}), ("", {})],
)
def test_tool_call_in_reply_is_translated(
    arguments: str, expected: dict[str, Any]
) -> None:
    response = _answer(_reply(_tool_call(arguments), "tool_calls"))

    assert response.candidates[0] == chat.Candidate(
        content=(
            chat.ToolUseBlock(
                tool_use_id="call-1",
                tool_name="get_weather",
                arguments=expected,
            ),
        ),
        stop_reason=chat.StopReason.TOOL_USE,
    )


@pytest.mark.parametrize(
    "cut_off", ["", '{"city": "Par', '{"a":' * 100_000], ids=len
)
def test_tool_call_cut_off_by_the_output_limit_is_left_out(
    cut_off: str,
) -> None:
    message = _tool_call('{"city": "Paris"}')
    message["content"] = "Checking."
    message["tool_calls"] += _tool_call(cut_off)["tool_calls"]

    response = _answer(_reply(message, "length"))

    assert response.candidates[0] == chat.Candidate(
        content=(
            chat.TextBlock(text="Checking."),
            chat.ToolUseBlock(
                tool_use_id="call-1",
                tool_name="get_weather",
                arguments={"city": "Paris"},
            ),
        ),
        stop_reason=chat.StopReason.OUTPUT_LIMIT,
    )
    assert response.usage == chat.Usage(input_tokens=12, output_tokens=3)


def test_refusal_is_reported_as_filtered() -> None:
    message = {"role": "assistant", "content": None, "refusal": "I can't."}

    assert _answer(_reply(message)).candidates[0] == chat.Candidate(
        content=(chat.TextBlock(text="I can't."),),
        stop_reason=chat.StopReason.CONTENT_FILTERED,
    )


def test_missing_usage_is_reported_as_unknown() -> None:
    assert _answer(_reply(usage=None)).usage is None


def test_too_few_candidates_are_rejected(
    respx_mock: respx.MockRouter,
) -> None:
    respx_mock.post(_URL).respond(json=_reply())

    with pytest.raises(errors.InvalidRequestError, match="one candidate"):
        _complete(_request(candidate_count=2))


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (400, errors.InvalidRequestError),
        (404, errors.InvalidRequestError),
        (429, errors.RateLimitError),
        (401, errors.UpstreamError),
        (403, errors.UpstreamError),
        (408, errors.UpstreamError),
        (302, errors.UpstreamError),
        (500, errors.UpstreamError),
        (503, errors.UpstreamError),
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
        status, json={"error": {"message": f"Problem with {_API_KEY}"}}
    )

    with pytest.raises(errors.PennyGateError) as error:
        _complete(_request())

    assert type(error.value) is expected
    assert _API_KEY not in str(error.value)
    assert _API_KEY not in caplog.text


@pytest.mark.parametrize("status", [401, 403])
def test_text_about_a_refused_key_is_neither_returned_nor_logged(
    respx_mock: respx.MockRouter,
    caplog: pytest.LogCaptureFixture,
    status: int,
) -> None:
    caplog.set_level(logging.DEBUG)
    # Providers can quote part of the key, which blanking it out would miss.
    respx_mock.post(_URL).respond(
        status, json={"error": {"message": "Bad key: sk-up***cret"}}
    )

    with pytest.raises(errors.UpstreamError) as error:
        _complete(_request())

    assert "sk-up" not in str(error.value)
    assert "sk-up" not in caplog.text


@pytest.mark.parametrize("quoted_key", ["sk-ab/cd", "sk-ab\\/cd"])
def test_key_with_a_slash_is_blanked_out_of_a_rejection_reason(
    respx_mock: respx.MockRouter, quoted_key: str
) -> None:
    respx_mock.post(_URL).respond(
        400, json={"error": {"message": f"Not allowed: {quoted_key}"}}
    )

    with pytest.raises(errors.InvalidRequestError) as error:
        _complete(_request(), api_key="sk-ab/cd")

    assert str(error.value).endswith("Not allowed: [redacted]")


def test_rejection_reason_is_returned_but_not_logged(
    respx_mock: respx.MockRouter, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    respx_mock.post(_URL).respond(
        400, json={"error": {"message": "Not allowed: 'my prompt'"}}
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


@pytest.mark.parametrize(
    "content",
    [
        "my answer",
        "{}",
        json.dumps(_reply(choices=[])),
        json.dumps(_reply(finish_reason="my answer")),
        json.dumps(_reply({"content": ["my answer"]})),
        json.dumps(_reply(_tool_call("{my answer"), "tool_calls")),
        json.dumps(_reply(_tool_call('["my answer"]'), "tool_calls")),
        json.dumps(_reply(_tool_call("[" * 100_000), "tool_calls")),
    ],
    ids=[
        "not-json",
        "no-choices-field",
        "no-choices",
        "unknown-finish-reason",
        "wrong-content-type",
        "broken-arguments",
        "arguments-not-an-object",
        "arguments-nested-too-deeply",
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
