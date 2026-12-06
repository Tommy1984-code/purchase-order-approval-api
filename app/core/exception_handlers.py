import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.exceptions import AppError, NavAuthenticationError
from app.schemas.common import ErrorResponse

logger = logging.getLogger("app.errors")


def _error_response(
    status_code: int,
    message: str,
    error_code: str,
    details: object | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    payload = ErrorResponse(
        message=message,
        error_code=error_code,
        details=details,
    )
    return JSONResponse(
        status_code=status_code,
        content=payload.model_dump(),
        headers=headers,
    )


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        if isinstance(exc, NavAuthenticationError):
            token = getattr(request.state, "session_token", None)
            if token:
                request.app.state.session_manager.revoke(token)
            return _error_response(
                401,
                "Your session is no longer valid. Please log in again.",
                "REAUTH_REQUIRED",
            )

        if exc.status_code >= 500:
            logger.error(
                "application_error",
                extra={"error_code": exc.error_code},
                exc_info=(type(exc), exc, exc.__traceback__),
            )
        return _error_response(
            exc.status_code,
            exc.message,
            exc.error_code,
            exc.details,
            exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        details = [
            {
                "field": ".".join(str(part) for part in error["loc"]),
                "message": error["msg"],
            }
            for error in exc.errors()
        ]
        return _error_response(
            422,
            "Request validation failed",
            "VALIDATION_ERROR",
            details,
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        if exc.status_code == 404:
            message, code = "Resource not found", "NOT_FOUND"
        elif exc.status_code == 405:
            message, code = "Method not allowed", "METHOD_NOT_ALLOWED"
        else:
            message, code = str(exc.detail), "HTTP_ERROR"
        return _error_response(exc.status_code, message, code)

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logger.error(
            "unhandled_exception",
            exc_info=(type(exc), exc, exc.__traceback__),
        )
        return _error_response(
            500,
            "An unexpected error occurred",
            "INTERNAL_ERROR",
        )
