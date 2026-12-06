from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import Settings
from app.core.exceptions import AuthenticationRequiredError
from app.services.approval_service import ApprovalService
from app.services.auth_service import AuthService
from app.services.nav_soap_client import NavClientProtocol, NavCredentials
from app.services.session_store import SessionManager

bearer_scheme = HTTPBearer(
    auto_error=False,
    scheme_name="BearerAuth",
    description="Access token returned by POST /api/v1/auth/login",
)


@dataclass(frozen=True, slots=True)
class AuthContext:
    token: str
    credentials: NavCredentials


def get_settings_from_state(request: Request) -> Settings:
    return request.app.state.settings


def get_nav_client(request: Request) -> NavClientProtocol:
    return request.app.state.nav_client


def get_session_manager(request: Request) -> SessionManager:
    return request.app.state.session_manager


def get_auth_service(request: Request) -> AuthService:
    return request.app.state.auth_service


def get_approval_service(request: Request) -> ApprovalService:
    return request.app.state.approval_service


SettingsDep = Annotated[Settings, Depends(get_settings_from_state)]
NavClientDep = Annotated[NavClientProtocol, Depends(get_nav_client)]
SessionsDep = Annotated[SessionManager, Depends(get_session_manager)]
AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
ApprovalServiceDep = Annotated[ApprovalService, Depends(get_approval_service)]


async def get_current_session(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Security(bearer_scheme)],
    sessions: SessionsDep,
) -> AuthContext:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationRequiredError()

    token = credentials.credentials.strip()
    if not token:
        raise AuthenticationRequiredError()

    nav_credentials = sessions.resolve(token)
    request.state.session_token = token
    return AuthContext(token=token, credentials=nav_credentials)


CurrentSessionDep = Annotated[AuthContext, Depends(get_current_session)]
