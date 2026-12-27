"""The interface every upstream provider implements (ADR 0006)."""

from typing import Protocol

from pennygate.schemas import chat


class ProviderAdapter(Protocol):
    """Sends neutral chat requests to one upstream provider.

    To add a provider, write one module in ``providers/`` with a class that
    has these methods. The class does not need to inherit from this one.

    An adapter only translates. It must not check budgets, use the cache,
    choose a model or retry: services do that, whichever provider is used.

    An adapter is shared by every request, so it must not keep state between
    calls. Take the shared ``httpx.AsyncClient`` in the constructor rather
    than creating one.

    The provider's API key must never appear in an error or a log line.
    Providers can quote it when they refuse it, so drop their text then, and
    blank the key out of any other text that is passed on.
    """

    async def complete(self, request: chat.ChatRequest) -> chat.ChatResponse:
        """Sends one request and waits for the complete answer.

        Translate every field of the request. When the provider has no
        equivalent for a field that affects the answer, raise
        ``InvalidRequestError``: never drop it silently. Leave out a field
        that is ``None``, so that the provider applies its own default.

        In the response, set ``served_model`` to ``request.model``, and
        convert token counts to the totals that ``Usage`` describes. Set
        ``usage`` to ``None`` when the provider does not report it. Leave out
        a tool call that the output limit cut off.

        Args:
            request: The request. Its ``model`` is a registered model name,
                never an alias. Ignore ``stream``: this method always returns
                a complete answer.

        Returns:
            The provider's answer in the neutral format.

        Raises:
            InvalidRequestError: The provider rejected the request, or cannot
                express it. The message can quote the prompt, so it must not
                be logged.
            RateLimitError: The provider is limiting PennyGate's requests.
            UpstreamError: The provider timed out, could not be reached,
                refused PennyGate's key, failed, or sent a reply that cannot
                be read. The message never quotes the prompt or the answer.
        """
        ...
