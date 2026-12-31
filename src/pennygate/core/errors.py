"""Domain error hierarchy for PennyGate."""


class PennyGateError(Exception):
    """Base exception for all PennyGate domain errors.

    Attributes:
        status_code: HTTP status code associated with this error.
        code: Short snake_case machine-readable error code.
        message: Human-readable error message.
    """

    status_code: int = 500
    code: str = "internal_error"

    def __init__(self, message: str = "An error occurred") -> None:
        """Initialize the error with a human-readable message.

        Args:
            message: Description of the error.
        """
        self.message = message
        super().__init__(message)


class InvalidRequestError(PennyGateError):
    """Raised when the client sends an invalid request."""

    status_code = 400
    code = "invalid_request"


class AuthenticationError(PennyGateError):
    """Raised when authentication credentials are missing or invalid."""

    status_code = 401
    code = "authentication_failed"


class BudgetExceededError(PennyGateError):
    """Raised when the account or key budget has been exceeded."""

    status_code = 402
    code = "budget_exceeded"


class PermissionDeniedError(PennyGateError):
    """Raised when the caller lacks permission for the requested action."""

    status_code = 403
    code = "permission_denied"


class NotFoundError(PennyGateError):
    """Raised when the resource that the caller named does not exist."""

    status_code = 404
    code = "not_found"


class RateLimitError(PennyGateError):
    """Raised when the caller exceeds the allowed request rate."""

    status_code = 429
    code = "rate_limited"


class UpstreamError(PennyGateError):
    """Raised when an upstream provider fails or returns an invalid response."""

    status_code = 502
    code = "upstream_error"
