from fastapi import APIRouter, Request

from app.api.deps import (
    AuthServiceDep,
    CompaniesDep,
    CompanyHeader,
    CurrentSessionDep,
)
from app.schemas.auth import LoginData, LoginRequest
from app.schemas.common import ApiResponse, ErrorResponse, LogoutData

router = APIRouter(prefix="/auth", tags=["Authentication"])

_LOGIN_RESPONSES = {
    400: {"model": ErrorResponse, "description": "Unknown company"},
    401: {"model": ErrorResponse, "description": "Invalid credentials"},
    422: {"model": ErrorResponse, "description": "Validation error"},
    429: {"model": ErrorResponse, "description": "Too many login attempts"},
    502: {"model": ErrorResponse, "description": "Upstream service error"},
    503: {"model": ErrorResponse, "description": "Upstream service unavailable"},
    504: {"model": ErrorResponse, "description": "Upstream service timeout"},
}


@router.post(
    "/login",
    response_model=ApiResponse[LoginData],
    summary="Authenticate a user",
    responses=_LOGIN_RESPONSES,
)
async def login(
    payload: LoginRequest,
    request: Request,
    auth: AuthServiceDep,
    companies: CompaniesDep,
    company_header: CompanyHeader = None,
) -> ApiResponse[LoginData]:
    company = companies.resolve(company_header)
    client_ip = request.client.host if request.client else "unknown"
    data = await auth.login(payload, client_ip, company)
    return ApiResponse(message="Login successful", data=data)


@router.post(
    "/logout",
    response_model=ApiResponse[LogoutData],
    summary="End the current session",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
    },
)
async def logout(
    session: CurrentSessionDep,
    auth: AuthServiceDep,
) -> ApiResponse[LogoutData]:
    sessions_stopped = await auth.logout(session.token)
    return ApiResponse(
        message="Logged out",
        data=LogoutData(sessions_stopped=sessions_stopped),
    )
