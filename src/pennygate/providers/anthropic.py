"""Adapter for Anthropic's Messages API."""

import logging
import re
from collections.abc import Sequence
from typing import Annotated
from typing import Literal

import httpx
import pydantic

from pennygate.core import errors
from pennygate.schemas import chat

logger = logging.getLogger(__name__)

# Anthropic requires this header on every Messages request.
_VERSION = "2023-06-01"

# The characters of an API key (RFC 6750). Quotes and backslashes are not
# among them: a provider's error can escape those, and then replacing the key
# with "[redacted]" would miss it.
_VALID_API_KEY = re.compile(r"[A-Za-z0-9._~+/-]+=*")

_STOP_REASONS = {
    "end_turn": chat.StopReason.COMPLETED,
    "max_tokens": chat.StopReason.OUTPUT_LIMIT,
    "model_context_window_exceeded": chat.StopReason.OUTPUT_LIMIT,
    "stop_sequence": chat.StopReason.STOP_SEQUENCE,
    "tool_use": chat.StopReason.TOOL_USE,
    "refusal": chat.StopReason.CONTENT_FILTERED,
}

# Stop reasons under which Anthropic may have cut a tool call off partway.
_TRUNCATED_STOP_REASONS = frozenset(
    {"max_tokens", "model_context_window_exceeded"}
)


class _Reply(pydantic.BaseModel):
    """Base for the parts of a reply that PennyGate reads."""

    # The input is completion text, which must not reach a log.
    model_config = pydantic.ConfigDict(hide_input_in_errors=True)


class _TextBlock(_Reply):
    type: Literal["text"]
    text: str


class _ToolUseBlock(_Reply):
    type: Literal["tool_use"]
    id: str
    name: str
    input: dict[str, pydantic.JsonValue]


# Models that think by default return these blocks. The neutral format has
# no reasoning blocks, so only their type is read and the rest is left out
# of the answer.
class _ThinkingBlock(_Reply):
    type: Literal["thinking"]


class _RedactedThinkingBlock(_Reply):
    type: Literal["redacted_thinking"]


type _ContentBlock = Annotated[
    _TextBlock | _ToolUseBlock | _ThinkingBlock | _RedactedThinkingBlock,
    pydantic.Field(discriminator="type"),
]


class _Usage(_Reply):
    input_tokens: int = pydantic.Field(ge=0)
    output_tokens: int = pydantic.Field(ge=0)
    # Tokens that Anthropic read from or wrote to its prompt cache. The
    # neutral format counts them as input tokens. Anthropic can also send
    # null, which counts as zero.
    cache_creation_input_tokens: int | None = pydantic.Field(default=0, ge=0)
    cache_read_input_tokens: int | None = pydantic.Field(default=0, ge=0)


class _Message(_Reply):
    content: list[_ContentBlock]
    stop_reason: Literal[
        "end_turn",
        "max_tokens",
        "model_context_window_exceeded",
        "stop_sequence",
        "tool_use",
        "refusal",
    ]
    usage: _Usage | None = None


class _ErrorDetail(_Reply):
    message: str


class _ErrorBody(_Reply):
    error: _ErrorDetail


class AnthropicAdapter:
    """Calls Anthropic's Messages API.

    Implements ``ProviderAdapter``.
    """

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        client: httpx.AsyncClient,
    ) -> None:
        """Creates an adapter for Anthropic.

        Args:
            base_url: The API's root, such as
                ``https://api.anthropic.com/v1``. It must not contain a
                login, a query or a fragment, and must use ``https``.
            api_key: Anthropic's API key. Whitespace around it is removed.
            client: The shared HTTP client. Its timeout applies to every
                call, so it must allow for slow answers.

        Raises:
            ValueError: The URL or the key is not allowed. The message
                quotes neither the URL's secret parts nor the key.
        """
        # These start the parts of a URL that can hold a secret, and the URL
        # is logged when a call fails.
        if any(character in base_url for character in "@?#"):
            raise ValueError("The base URL must not contain '@', '?' or '#'")
        try:
            url = httpx.URL(base_url)
        except httpx.InvalidURL:
            # Not chained: the original error quotes part of the URL.
            raise ValueError("The base URL is malformed") from None
        if url.scheme not in ("http", "https") or not url.host:
            raise ValueError(
                "The base URL must start with http:// or https:// and a host"
            )
        if url.scheme != "https":
            raise ValueError("An API key can only be sent over https")
        api_key = api_key.strip()
        # httpx's own error for a bad header quotes the key.
        if not _VALID_API_KEY.fullmatch(api_key):
            raise ValueError(
                "The API key is empty or has a character that is not "
                "allowed in a key"
            )
        self._url = f"{base_url.rstrip('/')}/messages"
        self._api_key = api_key
        self._client = client

    async def complete(self, request: chat.ChatRequest) -> chat.ChatResponse:
        """Sends one request and waits for the complete answer.

        Args:
            request: The request, with a registered model name.

        Returns:
            The provider's answer in the neutral format.

        Raises:
            InvalidRequestError: The provider rejected the request, or the
                request has a field that Anthropic cannot express.
            ValueError: The request does not set ``max_output_tokens``. The
                service fills it in from the registry before calling the
                adapter, so this is a PennyGate bug, not a client error.
            RateLimitError: The provider is limiting PennyGate's requests.
            UpstreamError: The provider timed out, could not be reached,
                refused PennyGate's key, failed, or sent an unreadable reply.
        """
        # Anthropic generates one candidate per request and has no "n".
        if request.candidate_count > 1:
            raise errors.InvalidRequestError(
                "Anthropic does not support more than one candidate"
            )
        # The neutral format allows 0 to 2; Anthropic allows 0 to 1.
        if request.temperature is not None and request.temperature > 1:
            raise errors.InvalidRequestError(
                "Anthropic's temperature must be between 0 and 1"
            )
        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": _VERSION,
        }
        try:
            response = await self._client.post(
                self._url,
                json=_to_body(request),
                headers=headers,
                # The key must not follow a redirect to another scheme or
                # host, even if the shared client was built to follow them.
                follow_redirects=False,
            )
        except httpx.TimeoutException as error:
            raise errors.UpstreamError("The provider timed out") from error
        except httpx.RequestError as error:
            raise errors.UpstreamError(
                "The provider could not be reached"
            ) from error
        if not response.is_success:
            raise self._to_error(response)
        try:
            return _to_response(response.content, request.model)
        except (ValueError, RecursionError):
            # Not chained: a validation error can quote the answer, for
            # example an unknown content block type.
            raise errors.UpstreamError(
                "The provider sent a reply that could not be read"
            ) from None

    def _to_error(self, response: httpx.Response) -> errors.PennyGateError:
        """Chooses the error for a reply whose status is not a success."""
        status = response.status_code
        if status == 429:
            return errors.RateLimitError(
                "The provider is limiting PennyGate's requests"
            )
        # The caller cannot fix these: 401 and 403 are about PennyGate's own
        # key, 402 is PennyGate's billing, 408 is a timeout, and 529 is
        # Anthropic's overloaded state. The provider's text is not used,
        # because it can quote the key.
        if status in (401, 402, 403, 408, 529) or not response.is_client_error:
            logger.warning("Provider at %s returned %d", self._url, status)
            return errors.UpstreamError(f"The provider returned {status}")
        try:
            body = _ErrorBody.model_validate_json(response.content)
        except pydantic.ValidationError:
            return errors.InvalidRequestError(
                f"The provider rejected the request with {status}"
            )
        # Not logged, because it can quote the prompt.
        message = body.error.message
        # JSON quoted inside the message can write "/" as "\/".
        escaped_key = self._api_key.replace("/", "\\/")
        for key in (self._api_key, escaped_key):
            message = message.replace(key, "[redacted]")
        return errors.InvalidRequestError(
            f"The provider rejected the request: {message}"
        )


def _to_body(request: chat.ChatRequest) -> dict[str, object]:
    """Translates a request into a Messages request body."""
    max_tokens = request.max_output_tokens
    if max_tokens is None:
        # The service fills this in from the registry before the adapter is
        # called, so a missing value is a PennyGate bug.
        raise ValueError("max_output_tokens is required")
    body: dict[str, object] = {
        "model": request.model,
        "max_tokens": max_tokens,
        "messages": [_to_message(message) for message in request.messages],
    }
    if request.system_prompt is not None:
        body["system"] = request.system_prompt
    if request.tools:
        body["tools"] = [_to_tool(tool) for tool in request.tools]
    if request.stop_sequences:
        body["stop_sequences"] = list(request.stop_sequences)
    optional = {
        "temperature": request.temperature,
        "top_p": request.top_p,
    }
    body.update({k: v for k, v in optional.items() if v is not None})
    if request.end_user_id is not None:
        body["metadata"] = {"user_id": request.end_user_id}
    return body


def _to_message(message: chat.Message) -> dict[str, object]:
    """Translates a turn into a Messages message with content blocks."""
    blocks: list[dict[str, object]] = []
    for block in message.content:
        if isinstance(block, chat.TextBlock):
            blocks.append({"type": "text", "text": block.text})
        elif isinstance(block, chat.ToolUseBlock):
            blocks.append(
                {
                    "type": "tool_use",
                    "id": block.tool_use_id,
                    "name": block.tool_name,
                    "input": block.arguments,
                }
            )
        else:
            blocks.append(
                {
                    "type": "tool_result",
                    "tool_use_id": block.tool_use_id,
                    "content": _to_tool_result_content(block.content),
                }
            )
    return {"role": message.role, "content": blocks}


def _to_tool_result_content(blocks: Sequence[chat.TextBlock]) -> object:
    """Returns a tool result's text, as a string or as separate blocks."""
    if not blocks:
        return ""
    if len(blocks) == 1:
        return blocks[0].text
    return [{"type": "text", "text": block.text} for block in blocks]


def _to_tool(tool: chat.ToolDefinition) -> dict[str, object]:
    """Translates a tool definition into a Messages tool."""
    schema = tool.parameters_schema
    if "type" not in schema:
        # Anthropic requires a schema type; a schema without one describes
        # an object. Copy it so the caller's dict is not changed.
        schema = {"type": "object", **schema}
    translated: dict[str, object] = {
        "name": tool.name,
        "input_schema": schema,
    }
    if tool.description is not None:
        translated["description"] = tool.description
    return translated


def _to_response(content: bytes, model: str) -> chat.ChatResponse:
    """Translates a Messages reply into the neutral format.

    Args:
        content: The reply's JSON body.
        model: The registered name of the model that was called.

    Returns:
        The reply in the neutral format.

    Raises:
        ValueError: The reply is not valid. Pydantic's validation errors are
            a subclass.
        RecursionError: The reply is nested too deeply to validate.
    """
    message = _Message.model_validate_json(content)
    blocks: list[chat.ResponseBlock] = []
    # Thinking blocks have no neutral equivalent, so they are left out.
    content_blocks: list[_TextBlock | _ToolUseBlock] = [
        block
        for block in message.content
        if isinstance(block, (_TextBlock, _ToolUseBlock))
    ]
    if message.stop_reason == "refusal":
        # Anthropic says to discard the partial output of a refusal, so
        # neither its text nor a tool call reaches the caller.
        content_blocks.clear()
    elif (
        message.stop_reason in _TRUNCATED_STOP_REASONS
        and content_blocks
        and isinstance(content_blocks[-1], _ToolUseBlock)
    ):
        # The output limit cut this call off, so its input may be partial.
        content_blocks.pop()
    for block in content_blocks:
        if isinstance(block, _TextBlock):
            blocks.append(chat.TextBlock(text=block.text))
        else:
            blocks.append(
                chat.ToolUseBlock(
                    tool_use_id=block.id,
                    tool_name=block.name,
                    arguments=block.input,
                )
            )
    usage = None
    if message.usage is not None:
        usage = chat.Usage(
            input_tokens=(
                message.usage.input_tokens
                + (message.usage.cache_creation_input_tokens or 0)
                + (message.usage.cache_read_input_tokens or 0)
            ),
            output_tokens=message.usage.output_tokens,
        )
    return chat.ChatResponse(
        candidates=(
            chat.Candidate(
                content=tuple(blocks),
                stop_reason=_STOP_REASONS[message.stop_reason],
            ),
        ),
        usage=usage,
        served_model=model,
    )
