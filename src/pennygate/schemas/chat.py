"""PennyGate's neutral chat format (ADR 0006).

Every request and response inside PennyGate uses these models. No SDK's or
provider's schema is canonical, so the names here are PennyGate's own.

How adapters use the format:

- A client adapter (``clients/``) parses its SDK's request into a
  ``ChatRequest``, and renders a ``ChatResponse`` in its SDK's format.
- A provider adapter (``providers/``) translates a ``ChatRequest`` into its
  provider's request, and the provider's reply into a ``ChatResponse``.
- A feature these models cannot express is rejected with a ``400``, unless
  the client format and provider match. It is never silently dropped.

Models are immutable and reject unknown fields. Sequences are tuples, but JSON
objects (``arguments`` and ``parameters_schema``) are plain dicts that Python
cannot freeze: treat them as read-only.

Validation errors can hold prompt text. ``ValidationError.errors()`` includes
the raw input, so call ``errors(include_input=False)``. Messages and
locations can still echo client input, such as an unknown block ``type`` or
field name: remove it before sending them to clients or logs.
"""

import enum
import json
from typing import Annotated
from typing import Literal
from typing import Self

from pydantic import AfterValidator
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import JsonValue
from pydantic import model_validator


def _check_encodable(value: str) -> str:
    try:
        value.encode()
    except UnicodeEncodeError:
        # The original error holds the whole text, which may be a prompt.
        raise ValueError("text cannot be encoded as UTF-8") from None
    return value


def _check_json(value: dict[str, JsonValue]) -> dict[str, JsonValue]:
    _check_encodable(json.dumps(value, allow_nan=False, ensure_ascii=False))
    return value


type _Text = Annotated[str, AfterValidator(_check_encodable)]
type _JsonObject = Annotated[dict[str, JsonValue], AfterValidator(_check_json)]


class _NeutralModel(BaseModel):
    """Shared configuration for every neutral model."""

    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        # Only covers str(error): errors() still includes the input.
        hide_input_in_errors=True,
    )


class TextBlock(_NeutralModel):
    """Plain text.

    Attributes:
        type: Identifies the block type.
        text: The text itself.
    """

    type: Literal["text"] = "text"
    text: _Text


class ToolUseBlock(_NeutralModel):
    """The model's request to call one of the caller's tools.

    Attributes:
        type: Identifies the block type.
        tool_use_id: Links this call to its ``ToolResultBlock``.
        tool_name: Name of the ``ToolDefinition`` to call.
        arguments: Arguments for the tool, as a decoded JSON object.
    """

    type: Literal["tool_use"] = "tool_use"
    tool_use_id: _Text
    tool_name: _Text
    arguments: _JsonObject


class ToolResultBlock(_NeutralModel):
    """The caller's result for an earlier tool call.

    Attributes:
        type: Identifies the block type.
        tool_use_id: The ``ToolUseBlock`` this result answers.
        content: What the tool returned. Empty if it returned nothing.
    """

    type: Literal["tool_result"] = "tool_result"
    tool_use_id: _Text
    content: tuple[TextBlock, ...]


# New block types, such as images, are added to these unions.
type ContentBlock = Annotated[
    TextBlock | ToolUseBlock | ToolResultBlock, Field(discriminator="type")
]
type ResponseBlock = Annotated[
    TextBlock | ToolUseBlock, Field(discriminator="type")
]


class Message(_NeutralModel):
    """One turn of the conversation.

    Attributes:
        role: Who produced the turn. System prompts are not messages: they go
            in ``ChatRequest.system_prompt``.
        content: The turn's blocks, in order. Tool use is only valid from the
            assistant, and tool results only from the user.
    """

    role: Literal["user", "assistant"]
    content: Annotated[tuple[ContentBlock, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def _check_blocks_match_role(self) -> Self:
        for block in self.content:
            if isinstance(block, ToolUseBlock) and self.role != "assistant":
                raise ValueError("tool use is only valid from the assistant")
            if isinstance(block, ToolResultBlock) and self.role != "user":
                raise ValueError("tool results are only valid from the user")
        return self


class ToolDefinition(_NeutralModel):
    """A tool the model may call.

    Attributes:
        name: Name the model uses to call the tool.
        description: What the tool does, or ``None`` if not given.
        parameters_schema: JSON Schema of the tool's arguments.
    """

    name: _Text
    description: _Text | None = None
    parameters_schema: _JsonObject


class ChatRequest(_NeutralModel):
    """A chat request, whichever SDK sent it.

    An optional field is ``None`` when the client did not send it. Adapters
    must not fill in a default, because the cache rules depend on the
    difference (ADR 0002).

    Attributes:
        model: Model name or alias, as the client sent it.
        system_prompt: Instructions that apply to the whole conversation.
        messages: The conversation, oldest turn first.
        tools: Tools the model may call.
        temperature: Sampling temperature. The range is the widest any
            provider accepts, so a provider adapter with a narrower range
            must reject values it cannot send.
        top_p: Nucleus sampling probability mass.
        max_output_tokens: Most tokens the model may generate per candidate.
        stop_sequences: Strings that end generation.
        candidate_count: How many alternative answers to generate.
        end_user_id: The calling app's own ID for its end user.
        stream: Whether the client wants a streamed response.
    """

    model: _Text
    system_prompt: _Text | None = None
    messages: Annotated[tuple[Message, ...], Field(min_length=1)]
    tools: tuple[ToolDefinition, ...] = ()
    temperature: Annotated[float, Field(ge=0, le=2)] | None = None
    top_p: Annotated[float, Field(ge=0, le=1)] | None = None
    max_output_tokens: Annotated[int, Field(ge=1)] | None = None
    stop_sequences: tuple[_Text, ...] = ()
    candidate_count: Annotated[int, Field(ge=1)] = 1
    end_user_id: _Text | None = None
    stream: bool = False


class StopReason(enum.StrEnum):
    """Why the model stopped generating.

    Attributes:
        COMPLETED: The model finished its answer. Also used when a provider
            does not say whether a stop sequence ended it.
        OUTPUT_LIMIT: The output token limit was reached.
        STOP_SEQUENCE: One of the request's stop sequences was generated.
        TOOL_USE: The model is waiting for tool results.
        CONTENT_FILTERED: The provider or model withheld the answer.
    """

    COMPLETED = "completed"
    OUTPUT_LIMIT = "output_limit"
    STOP_SEQUENCE = "stop_sequence"
    TOOL_USE = "tool_use"
    CONTENT_FILTERED = "content_filtered"


class Usage(_NeutralModel):
    """Tokens used by a request, across all of its candidates.

    Providers count differently, so provider adapters must convert to these
    totals.

    Attributes:
        input_tokens: All input tokens, including any the provider read from
            or wrote to its own prompt cache.
        output_tokens: All generated tokens, including reasoning tokens.
    """

    input_tokens: Annotated[int, Field(ge=0)]
    output_tokens: Annotated[int, Field(ge=0)]


class Candidate(_NeutralModel):
    """One complete answer from the model.

    Attributes:
        content: The answer's blocks, in order. Empty if nothing was
            generated, for example when the answer was filtered.
        stop_reason: Why this answer ended.
    """

    content: tuple[ResponseBlock, ...]
    stop_reason: StopReason


class ChatResponse(_NeutralModel):
    """A complete chat response, whichever provider served it.

    Attributes:
        candidates: The answers, usually exactly one.
        usage: Tokens used, or ``None`` if the provider did not report them.
            Never guess zero: unknown usage is charged at the full budget
            reservation (ADR 0004).
        served_model: Registry name of the model that answered, which may be
            a fallback. Not the dated name a provider may echo back, because
            cost is looked up by this name.
    """

    candidates: Annotated[tuple[Candidate, ...], Field(min_length=1)]
    usage: Usage | None
    served_model: _Text
