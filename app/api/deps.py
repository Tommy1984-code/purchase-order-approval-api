from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, Request, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.companies import Company, CompanyRegistry
from app.core.config import Settings
from app.core.exceptions import AuthenticationRequiredError, CompanyMismatchError
from app.services.approval_service import ApprovalService
from app.services.auth_service import AuthService
from app.services.nav_soap_client import NavClientProtocol, NavCredentials
from app.services.released_order_service import ReleasedOrderService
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
    company: Company


def get_settings_from_state(request: Request) -> Settings:
    return request.app.state.settings


def get_company_registry(request: Request) -> CompanyRegistry:
    return request.app.state.companies


def get_nav_client(request: Request) -> NavClientProtocol:
    return request.app.state.nav_client


def get_session_manager(request: Request) -> SessionManager:
    return request.app.state.session_manager


def get_auth_service(request: Request) -> AuthService:
    return request.app.state.auth_service


def get_approval_service(request: Request) -> ApprovalService:
    return request.app.state.approval_service


def get_released_order_service(request: Request) -> ReleasedOrderService:
    return request.app.state.released_order_service


SettingsDep = Annotated[Settings, Depends(get_settings_from_state)]
CompaniesDep = Annotated[CompanyRegistry, Depends(get_company_registry)]
NavClientDep = Annotated[NavClientProtocol, Depends(get_nav_client)]
SessionsDep = Annotated[SessionManager, Depends(get_session_manager)]
AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
ApprovalServiceDep = Annotated[ApprovalService, Depends(get_approval_service)]
ReleasedOrderServiceDep = Annotated[
    ReleasedOrderService, Depends(get_released_order_service)
]

CompanyHeader = Annotated[
    str | None,
    Header(
        alias="X-Company",
        description="Company title, for example 'ASKU' or 'Girum Hospital'",
    ),
]


async def get_current_session(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Security(bearer_scheme)],
    sessions: SessionsDep,
    companies: CompaniesDep,
    company_header: CompanyHeader = None,
) -> AuthContext:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationRequiredError()

    token = credentials.credentials.strip()
    if not token:
        raise AuthenticationRequiredError()

    nav_credentials = sessions.resolve(token)
    company = companies.get(nav_credentials.company)

    if company_header and company_header.strip():
        requested = companies.resolve(company_header)
        if requested.id != company.id:
            raise CompanyMismatchError()

    request.state.session_token = token
    return AuthContext(token=token, credentials=nav_credentials, company=company)


CurrentSessionDep = Annotated[AuthContext, Depends(get_current_session)]
