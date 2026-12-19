import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware

from app.api.router import api_router
from app.core.companies import CompanyRegistry
from app.core.config import Settings, get_settings
from app.core.exception_handlers import register_exception_handlers
from app.core.logging import setup_logging
from app.middleware.docs_gate import DocsLocalOnlyMiddleware
from app.middleware.request_context import RequestContextMiddleware
from app.services.approval_service import ApprovalService
from app.services.auth_service import AuthService
from app.services.nav_soap_client import NavClientProtocol, NavRouter, NavSoapClient
from app.services.released_order_service import ReleasedOrderService
from app.services.session_store import SessionManager

logger = logging.getLogger("app")

OPENAPI_TAGS = [
    {
        "name": "Health",
        "description": "Service and connectivity checks.",
    },
    {
        "name": "Companies",
        "description": "Companies available to the client application.",
    },
    {
        "name": "Authentication",
        "description": "Sign in and manage the session token.",
    },
    {
        "name": "Approvals",
        "description": "Pending Purchase Orders and whole-order approval or rejection.",
    },
    {
        "name": "Released Orders",
        "description": "Approved Purchase Orders that are released and waiting for invoice.",
    },
]


def create_app(
    settings: Settings | None = None,
    nav_client: NavClientProtocol | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    setup_logging(settings)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        logger.info(
            "application_started environment=%s version=%s",
            settings.environment,
            settings.app_version,
        )
        if not settings.nav_verify_ssl:
            logger.warning("Upstream TLS certificate verification is disabled")

        yield

        logger.info("application_stopped")

    docs_enabled = settings.docs_enabled
    app = FastAPI(
        title=settings.app_name,
        summary=settings.app_summary,
        description=settings.app_description,
        version=settings.app_version,
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
        root_path=settings.root_path,
        lifespan=lifespan,
        openapi_tags=OPENAPI_TAGS,
        swagger_ui_parameters={"persistAuthorization": True},
    )

    app.state.settings = settings
    app.state.companies = CompanyRegistry.from_settings(settings)
    if nav_client is not None:
        app.state.nav_client = nav_client
    else:
        clients = {
            company.id: NavSoapClient(
                settings,
                soap_url=company.soap_url,
                soap_namespace=company.soap_namespace,
            )
            for company in app.state.companies.companies
        }
        app.state.nav_client = NavRouter(
            clients,
            default_id=app.state.companies.default.id,
        )
    app.state.session_manager = SessionManager(settings)
    app.state.auth_service = AuthService(
        app.state.nav_client,
        app.state.session_manager,
        settings,
        app.state.companies,
    )
    app.state.approval_service = ApprovalService(
        app.state.nav_client,
        settings,
    )
    app.state.released_order_service = ReleasedOrderService(app.state.nav_client)

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "OPTIONS"],
            allow_headers=[
                "Authorization",
                "Content-Type",
                "X-Company",
                "X-Request-ID",
            ],
        )

    if settings.trusted_hosts != ["*"]:
        app.add_middleware(
            TrustedHostMiddleware,
            allowed_hosts=settings.trusted_hosts,
        )

    if docs_enabled and settings.docs_local_only:
        app.add_middleware(DocsLocalOnlyMiddleware)

    app.add_middleware(RequestContextMiddleware)
    register_exception_handlers(app)
    app.include_router(api_router, prefix=settings.api_v1_prefix)

    @app.get("/", include_in_schema=False)
    async def root() -> dict[str, object]:
        return {
            "name": settings.app_name,
            "version": settings.app_version,
            "docs": "/docs" if docs_enabled else None,
        }

    return app


app = create_app()
