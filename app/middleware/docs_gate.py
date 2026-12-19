from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.schemas.common import ErrorResponse

_LOCAL_HOSTNAMES = frozenset({"localhost", "127.0.0.1", "::1"})
_DOCS_PATHS = frozenset({"/docs", "/redoc", "/openapi.json"})


def _is_docs_path(path: str) -> bool:
    normalized = path.rstrip("/") or "/"
    if normalized in _DOCS_PATHS:
        return True
    return normalized.startswith(("/docs/", "/redoc/"))


def _hostname(value: str) -> str:
    host = value.strip().lower()
    if host.startswith("["):
        end = host.find("]")
        return host[1:end] if end != -1 else host
    return host.split(":", 1)[0]


def _is_local_hostname(value: str) -> bool:
    return _hostname(value) in _LOCAL_HOSTNAMES


def _is_local_request(scope: Scope) -> bool:
    hosts: list[str] = []
    forwarded_hosts: list[str] = []
    forwarded_for: list[str] = []

    for key, value in scope.get("headers", []):
        name = key.decode("latin-1").lower()
        text = value.decode("latin-1")
        if name == "host":
            hosts.append(text)
        elif name == "x-forwarded-host":
            forwarded_hosts.extend(part for part in text.split(",") if part.strip())
        elif name == "x-forwarded-for":
            forwarded_for.extend(part for part in text.split(",") if part.strip())

    if not hosts or not all(_is_local_hostname(host) for host in hosts):
        return False
    if not all(_is_local_hostname(host) for host in forwarded_hosts):
        return False
    return all(_is_local_hostname(ip) for ip in forwarded_for)


class DocsLocalOnlyMiddleware:
    """Serves the docs only on local addresses when the API is tunnelled."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] == "http"
            and _is_docs_path(scope.get("path", ""))
            and not _is_local_request(scope)
        ):
            response = JSONResponse(
                status_code=404,
                content=ErrorResponse(
                    message="Resource not found",
                    error_code="NOT_FOUND",
                ).model_dump(),
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)
