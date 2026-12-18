from typing import Any, Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class ApiResponse(BaseModel, Generic[T]):
    success: bool = True
    message: str
    data: T


class ErrorResponse(BaseModel):
    success: bool = False
    message: str
    error_code: str
    details: Any | None = None


class ValidationErrorDetail(BaseModel):
    field: str
    message: str


class HealthData(BaseModel):
    status: str
    version: str


class ConnectionHealthData(BaseModel):
    connected: bool
    pending_count: int
    identity: str
    company: str = ""


class LogoutData(BaseModel):
    logged_out: bool = True
    sessions_stopped: int = 0
