from typing import Any

import pydantic
import pytest

from pennygate.schemas import chat

_USER_TURN = {
    "role": "user",
    "content": [{"type": "text", "text": "What is the weather in Paris?"}],
}
_TOOL_USE = {
    "type": "tool_use",
    "tool_use_id": "call-1",
    "tool_name": "get_weather",
    "arguments": {"city": "Paris", "days": [1, 2]},
}
_TOOL_RESULT = {
    "type": "tool_result",
    "tool_use_id": "call-1",
    "content": [{"type": "text", "text": "18C"}],
}


def _request(**overrides: Any) -> chat.ChatRequest:
    fields = {"model": "support-bot", "messages": [_USER_TURN], **overrides}
    return chat.ChatRequest.model_validate(fields)


def test_request_with_every_field_and_block_type_parses() -> None:
    request = _request(
        system_prompt="Be brief.",
        messages=[
            _USER_TURN,
            {"role": "assistant", "content": [_TOOL_USE]},
            {"role": "user", "content": [_TOOL_RESULT]},
        ],
        tools=[
            {
                "name": "get_weather",
                "description": "Looks up a forecast.",
                "parameters_schema": {"type": "object"},
            }
        ],
        temperature=0.5,
        top_p=0.9,
        max_output_tokens=100,
        stop_sequences=["END"],
        candidate_count=2,
        end_user_id="user-7",
        stream=True,
    )

    assert [message.content for message in request.messages] == [
        (chat.TextBlock(text="What is the weather in Paris?"),),
        (
            chat.ToolUseBlock(
                tool_use_id="call-1",
                tool_name="get_weather",
                arguments={"city": "Paris", "days": [1, 2]},
            ),
        ),
        (
            chat.ToolResultBlock(
                tool_use_id="call-1", content=(chat.TextBlock(text="18C"),)
            ),
        ),
    ]
    as_json = request.model_dump_json()
    assert chat.ChatRequest.model_validate_json(as_json) == request


def test_unsent_sampling_parameters_stay_none() -> None:
    request = _request()

    assert request.temperature is None
    assert request.top_p is None
    assert request.max_output_tokens is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("messages", []),
        ("max_output_tokens", -1),
        ("max_output_tokens", 0),
        ("temperature", -0.1),
        ("temperature", 2.1),
        ("temperature", float("nan")),
        ("top_p", -0.1),
        ("top_p", 1.1),
        ("candidate_count", 0),
        ("unknown_field", "value"),
    ],
)
def test_invalid_request_field_is_rejected(field: str, value: Any) -> None:
    with pytest.raises(pydantic.ValidationError) as error:
        _request(**{field: value})

    assert [e["loc"] for e in error.value.errors()] == [(field,)]


@pytest.mark.parametrize("temperature", [0, 2])
def test_temperature_range_is_inclusive(temperature: float) -> None:
    assert _request(temperature=temperature).temperature == temperature


@pytest.mark.parametrize(
    ("role", "content", "error"),
    [
        ("system", _USER_TURN["content"], "'user' or 'assistant'"),
        ("user", [], "at least 1 item"),
        ("user", [{"type": "video"}], "does not match any of the expected"),
        ("user", [_TOOL_USE], "tool use is only valid from the assistant"),
        ("assistant", [_TOOL_RESULT], "tool results are only valid from"),
    ],
)
def test_invalid_message_is_rejected(
    role: str, content: Any, error: str
) -> None:
    with pytest.raises(pydantic.ValidationError, match=error):
        chat.Message.model_validate({"role": role, "content": content})


@pytest.mark.parametrize("number", [float("nan"), float("inf"), -float("inf")])
def test_non_finite_number_in_tool_json_is_rejected(number: float) -> None:
    nested = {"a": [{"b": number}]}

    with pytest.raises(pydantic.ValidationError, match="arguments"):
        chat.ToolUseBlock.model_validate({**_TOOL_USE, "arguments": nested})
    with pytest.raises(pydantic.ValidationError, match="parameters_schema"):
        chat.ToolDefinition(name="get_weather", parameters_schema=nested)


@pytest.mark.parametrize(
    ("model", "field", "value"),
    [
        (chat.TextBlock, "text", "\ud800"),
        (chat.ToolUseBlock, "tool_use_id", "\ud800"),
        (chat.ToolUseBlock, "tool_name", "\ud800"),
        (chat.ToolUseBlock, "arguments", {"a": ["\ud800"]}),
        (chat.ToolUseBlock, "arguments", {"\ud800": 1}),
        (chat.ToolResultBlock, "tool_use_id", "\ud800"),
        (chat.ToolDefinition, "name", "\ud800"),
        (chat.ToolDefinition, "description", "\ud800"),
        (chat.ToolDefinition, "parameters_schema", {"a": "\ud800"}),
        (chat.ChatRequest, "model", "\ud800"),
        (chat.ChatRequest, "system_prompt", "\ud800"),
        (chat.ChatRequest, "stop_sequences", ["\ud800"]),
        (chat.ChatRequest, "end_user_id", "\ud800"),
        (chat.ChatResponse, "served_model", "\ud800"),
    ],
)
def test_text_that_utf8_cannot_encode_is_rejected(
    model: type[pydantic.BaseModel], field: str, value: Any
) -> None:
    with pytest.raises(pydantic.ValidationError) as error:
        model.model_validate({field: value})

    # Fields left out are reported as missing, which is not under test.
    invalid = [e for e in error.value.errors() if e["type"] != "missing"]
    assert [e["loc"][0] for e in invalid] == [field]


def test_models_are_immutable() -> None:
    request = _request()

    with pytest.raises(pydantic.ValidationError, match="frozen"):
        request.model = "other"  # type: ignore[misc]  # frozen on purpose


@pytest.mark.parametrize("text", [["my secret prompt"], "my secret \ud800"])
def test_validation_error_hides_prompt_text(text: Any) -> None:
    block = {"type": "text", "text": text}

    with pytest.raises(pydantic.ValidationError) as error:
        _request(messages=[{"role": "user", "content": [block]}])

    assert "secret" not in str(error.value)
    assert "secret" not in str(error.value.errors(include_input=False))


def test_response_with_several_candidates_parses() -> None:
    response = chat.ChatResponse.model_validate(
        {
            "candidates": [
                {"content": [_TOOL_USE], "stop_reason": "tool_use"},
                {"content": [], "stop_reason": "content_filtered"},
            ],
            "usage": {"input_tokens": 12, "output_tokens": 0},
            "served_model": "small-model",
        }
    )

    assert [candidate.stop_reason for candidate in response.candidates] == [
        chat.StopReason.TOOL_USE,
        chat.StopReason.CONTENT_FILTERED,
    ]
    as_json = response.model_dump_json()
    assert chat.ChatResponse.model_validate_json(as_json) == response


def test_response_usage_must_be_stated_even_when_unknown() -> None:
    fields: dict[str, Any] = {
        "candidates": [{"content": [], "stop_reason": "completed"}],
        "served_model": "small-model",
    }

    with pytest.raises(pydantic.ValidationError, match="usage"):
        chat.ChatResponse.model_validate(fields)
    response = chat.ChatResponse.model_validate({**fields, "usage": None})
    assert response.usage is None


@pytest.mark.parametrize("field", ["input_tokens", "output_tokens"])
def test_negative_token_count_is_rejected(field: str) -> None:
    counts = {"input_tokens": 1, "output_tokens": 1, field: -1}

    with pytest.raises(pydantic.ValidationError, match=field):
        chat.Usage.model_validate(counts)


def test_response_without_candidates_is_rejected() -> None:
    with pytest.raises(pydantic.ValidationError, match="at least 1 item"):
        chat.ChatResponse(candidates=(), usage=None, served_model="small-model")
