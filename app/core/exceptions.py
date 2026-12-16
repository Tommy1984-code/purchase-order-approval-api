from typing import Any


class AppError(Exception):
    status_code: int = 500
    error_code: str = "INTERNAL_ERROR"
    default_message: str = "Unexpected error"

    def __init__(
        self,
        message: str | None = None,
        *,
        details: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.message = message or self.default_message
        self.details = details
        self.headers = headers or {}
        super().__init__(self.message)


class AuthenticationRequiredError(AppError):
    status_code = 401
    error_code = "AUTHENTICATION_REQUIRED"
    default_message = "Authentication required"


class InvalidCredentialsError(AppError):
    status_code = 401
    error_code = "INVALID_CREDENTIALS"
    default_message = "Invalid username or password"


class SessionExpiredError(AppError):
    status_code = 401
    error_code = "SESSION_EXPIRED"
    default_message = "Session expired. Please log in again."


class UnauthorizedError(AppError):
    status_code = 403
    error_code = "UNAUTHORIZED"
    default_message = "You are not authorized to perform this operation"


class OrderNotFoundError(AppError):
    status_code = 404
    error_code = "ORDER_NOT_FOUND"
    default_message = "Purchase Order not found or not assigned to you"


class OrderLineNotFoundError(AppError):
    status_code = 404
    error_code = "LINE_NOT_FOUND"
    default_message = "Purchase order line not found"


class NavBusinessError(AppError):
    status_code = 409
    error_code = "BUSINESS_ERROR"
    default_message = "The service rejected the request"


class NavSoapError(AppError):
    status_code = 502
    error_code = "UPSTREAM_ERROR"
    default_message = "The upstream service returned an error"


class NavResponseError(AppError):
    status_code = 502
    error_code = "INVALID_UPSTREAM_RESPONSE"
    default_message = "The upstream service returned an unexpected response"


class NavUnavailableError(AppError):
    status_code = 503
    error_code = "SERVICE_UNAVAILABLE"
    default_message = "The upstream service is unavailable"


class NavTimeoutError(AppError):
    status_code = 504
    error_code = "UPSTREAM_TIMEOUT"
    default_message = "The upstream request timed out"


class NavAuthenticationError(AppError):
    status_code = 401
    error_code = "CREDENTIALS_REJECTED"
    default_message = "The credentials were rejected"


class NavAuthorizationError(AppError):
    status_code = 403
    error_code = "ACCESS_DENIED"
    default_message = "Your account is not allowed to perform this operation"


class UnknownCompanyError(AppError):
    status_code = 400
    error_code = "UNKNOWN_COMPANY"
    default_message = "Unknown company. Check the X-Company header."


class CompanyMismatchError(AppError):
    status_code = 400
    error_code = "COMPANY_MISMATCH"
    default_message = (
        "This session belongs to a different company. Please log in again."
    )


class RateLimitExceededError(AppError):
    status_code = 429
    error_code = "RATE_LIMITED"
    default_message = "Too many login attempts. Try again later."

    def __init__(self, retry_after: int, message: str | None = None) -> None:
        self.retry_after = max(1, retry_after)
        super().__init__(message, headers={"Retry-After": str(self.retry_after)})
