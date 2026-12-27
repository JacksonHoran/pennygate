"""Adapter for providers that serve OpenAI's Chat Completions API."""

import json
import logging
import re
from collections.abc import Sequence
from typing import Literal

import httpx
import pydantic

from pennygate.core import errors
from pennygate.schemas import chat

logger = logging.getLogger(__name__)

# The characters of a bearer token (RFC 6750). Quotes and backslashes are not
# among them: a provider's error can escape those, and then replacing the key
# with "[redacted]" would miss it.
_VALID_API_KEY = re.compile(r"[A-Za-z0-9._~+/-]+=*")

_STOP_REASONS = {
    # OpenAI does not say whether a stop sequence ended the answer.
    "stop": chat.StopReason.COMPLETED,
    "length": chat.StopReason.OUTPUT_LIMIT,
    "tool_calls": chat.StopReason.TOOL_USE,
    "content_filter": chat.StopReason.CONTENT_FILTERED,
}


class _Reply(pydantic.BaseModel):
    """Base for the parts of a reply that PennyGate reads."""

    # The input is completion text, which must not reach a log.
    model_config = pydantic.ConfigDict(hide_input_in_errors=True)


class _Function(_Reply):
    name: str
    arguments: str


class _ToolCall(_Reply):
    id: str
    function: _Function


class _Message(_Reply):
    content: str | None = None
    refusal: str | None = None
    tool_calls: list[_ToolCall] | None = None


class _Choice(_Reply):
    message: _Message
    finish_reason: Literal["stop", "length", "tool_calls", "content_filter"]


class _Usage(_Reply):
    prompt_tokens: int
    completion_tokens: int


class _Completion(_Reply):
    choices: list[_Choice]
    usage: _Usage | None = None


class _ErrorDetail(_Reply):
    message: str


class _ErrorBody(_Reply):
    error: _ErrorDetail


class OpenAICompatibleAdapter:
    """Calls OpenAI, or a server with the same API such as Ollama.

    Implements ``ProviderAdapter``.
    """

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str | None,
        client: httpx.AsyncClient,
    ) -> None:
        """Creates an adapter for one provider.

        Args:
            base_url: The API's root, such as ``https://api.openai.com/v1``.
                It must not contain a login, a query or a fragment, and must
                use ``https`` if there is a key.
            api_key: The provider's key, or ``None`` if it does not use one.
                Whitespace around it is removed.
            client: The shared HTTP client. Its timeout applies to every
                call, so it must allow for slow answers.

        Raises:
            ValueError: The URL or the key is not allowed. The message quotes
                neither.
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
        if api_key is not None:
            if url.scheme != "https":
                raise ValueError("An API key can only be sent over https")
            api_key = api_key.strip()
            # httpx's own error for a bad header quotes the key.
            if not _VALID_API_KEY.fullmatch(api_key):
                raise ValueError(
                    "The API key is empty or has a character that is not "
                    "allowed in a key"
                )
        self._url = f"{base_url.rstrip('/')}/chat/completions"
        self._api_key = api_key
        self._client = client

    async def complete(self, request: chat.ChatRequest) -> chat.ChatResponse:
        """Sends one request and waits for the complete answer.

        Args:
            request: The request, with a registered model name.

        Returns:
            The provider's answer in the neutral format.

        Raises:
            InvalidRequestError: The provider rejected the request, or does
                not support several candidates.
            RateLimitError: The provider is limiting PennyGate's requests.
            UpstreamError: The provider timed out, could not be reached,
                refused PennyGate's key, failed, or sent an unreadable reply.
        """
        headers = {}
        if self._api_key is not None:
            headers["Authorization"] = f"Bearer {self._api_key}"
        try:
            response = await self._client.post(
                self._url, json=_to_body(request), headers=headers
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
            reply = _to_response(response.content, request.model)
        except (ValueError, RecursionError) as error:
            raise errors.UpstreamError(
                "The provider sent a reply that could not be read"
            ) from error
        # Ollama ignores "n" instead of rejecting it.
        if len(reply.candidates) < request.candidate_count:
            raise errors.InvalidRequestError(
                f"Model '{request.model}' does not support more than one "
                "candidate"
            )
        return reply

    def _to_error(self, response: httpx.Response) -> errors.PennyGateError:
        """Chooses the error for a reply whose status is not a success."""
        status = response.status_code
        if status == 429:
            return errors.RateLimitError(
                "The provider is limiting PennyGate's requests"
            )
        # The caller cannot fix these: 401 and 403 are about PennyGate's own
        # key, and 408 is a timeout. The provider's text is not used, because
        # it can quote the key.
        if status in (401, 403, 408) or not response.is_client_error:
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
        if self._api_key is not None:
            # JSON quoted inside the message can write "/" as "\/".
            escaped_key = self._api_key.replace("/", "\\/")
            for key in (self._api_key, escaped_key):
                message = message.replace(key, "[redacted]")
        return errors.InvalidRequestError(
            f"The provider rejected the request: {message}"
        )


def _to_body(request: chat.ChatRequest) -> dict[str, object]:
    """Translates a request into a Chat Completions request body."""
    messages: list[dict[str, object]] = []
    if request.system_prompt is not None:
        messages.append({"role": "system", "content": request.system_prompt})
    for message in request.messages:
        if message.role == "assistant":
            messages.append(_to_assistant_message(message))
        else:
            messages += _to_user_messages(message)

    body: dict[str, object] = {"model": request.model, "messages": messages}
    if request.tools:
        body["tools"] = [_to_tool(tool) for tool in request.tools]
    if request.stop_sequences:
        body["stop"] = list(request.stop_sequences)
    # Newer OpenAI models reject "n", even when it is 1.
    if request.candidate_count > 1:
        body["n"] = request.candidate_count
    optional = {
        "temperature": request.temperature,
        "top_p": request.top_p,
        "max_completion_tokens": request.max_output_tokens,
        "user": request.end_user_id,
    }
    body.update({k: v for k, v in optional.items() if v is not None})
    return body


def _to_assistant_message(message: chat.Message) -> dict[str, object]:
    texts = [b for b in message.content if isinstance(b, chat.TextBlock)]
    calls = [b for b in message.content if isinstance(b, chat.ToolUseBlock)]
    translated: dict[str, object] = {"role": "assistant"}
    if texts:
        translated["content"] = _to_content(texts)
    if calls:
        translated["tool_calls"] = [
            {
                "id": call.tool_use_id,
                "type": "function",
                "function": {
                    "name": call.tool_name,
                    "arguments": json.dumps(call.arguments),
                },
            }
            for call in calls
        ]
    return translated


def _to_user_messages(message: chat.Message) -> list[dict[str, object]]:
    """Splits a user turn, because OpenAI sends each tool result alone."""
    translated: list[dict[str, object]] = []
    texts: list[chat.TextBlock] = []
    for block in message.content:
        if isinstance(block, chat.TextBlock):
            texts.append(block)
        elif isinstance(block, chat.ToolResultBlock):
            # Text before a result must stay before it.
            if texts:
                translated.append(
                    {"role": "user", "content": _to_content(texts)}
                )
                texts = []
            translated.append(
                {
                    "role": "tool",
                    "tool_call_id": block.tool_use_id,
                    "content": _to_content(block.content),
                }
            )
    if texts:
        translated.append({"role": "user", "content": _to_content(texts)})
    return translated


def _to_content(blocks: Sequence[chat.TextBlock]) -> object:
    """Returns up to one block as a string, and several as separate parts."""
    if not blocks:
        return ""
    if len(blocks) == 1:
        return blocks[0].text
    return [{"type": "text", "text": block.text} for block in blocks]


def _to_tool(tool: chat.ToolDefinition) -> dict[str, object]:
    function: dict[str, object] = {
        "name": tool.name,
        "parameters": tool.parameters_schema,
    }
    if tool.description is not None:
        function["description"] = tool.description
    return {"type": "function", "function": function}


def _to_response(content: bytes, model: str) -> chat.ChatResponse:
    """Translates a reply.

    Args:
        content: The reply's JSON body.
        model: The registered name of the model that was called.

    Returns:
        The reply in the neutral format.

    Raises:
        ValueError: The reply is not valid. Pydantic's and ``json``'s errors
            are both subclasses.
        RecursionError: A tool call's arguments are nested too deeply.
    """
    completion = _Completion.model_validate_json(content)
    usage = None
    if completion.usage is not None:
        usage = chat.Usage(
            input_tokens=completion.usage.prompt_tokens,
            output_tokens=completion.usage.completion_tokens,
        )
    return chat.ChatResponse(
        candidates=tuple(_to_candidate(c) for c in completion.choices),
        usage=usage,
        served_model=model,
    )


def _to_candidate(choice: _Choice) -> chat.Candidate:
    message = choice.message
    blocks: list[chat.ResponseBlock] = []
    if message.content:
        blocks.append(chat.TextBlock(text=message.content))
    if message.refusal:
        blocks.append(chat.TextBlock(text=message.refusal))
    hit_limit = choice.finish_reason == "length"
    for call in message.tool_calls or []:
        # The limit can end the answer before a call's arguments start, or
        # in the middle of them. The app cannot run such a call.
        if hit_limit and not call.function.arguments:
            continue
        try:
            blocks.append(_to_tool_use(call))
        except (ValueError, RecursionError):
            if not hit_limit:
                raise
    return chat.Candidate(
        content=tuple(blocks),
        # OpenAI reports a refusal as a normal stop.
        stop_reason=chat.StopReason.CONTENT_FILTERED
        if message.refusal
        else _STOP_REASONS[choice.finish_reason],
    )


def _to_tool_use(call: _ToolCall) -> chat.ToolUseBlock:
    return chat.ToolUseBlock(
        tool_use_id=call.id,
        tool_name=call.function.name,
        # Some servers send no text for a tool that takes no arguments.
        arguments=json.loads(call.function.arguments or "{}"),
    )
