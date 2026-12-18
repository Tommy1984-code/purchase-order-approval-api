import logging
import math
import time
from collections import deque
from collections.abc import Callable

from app.core.companies import Company, CompanyRegistry
from app.core.config import Settings
from app.core.exceptions import (
    AppError,
    InvalidCredentialsError,
    NavAuthenticationError,
    NavAuthorizationError,
    RateLimitExceededError,
    UnauthorizedError,
)
from app.schemas.auth import LoginData, LoginRequest
from app.services.nav_soap_client import NavClientProtocol, NavCredentials
from app.services.session_store import SessionManager

logger = logging.getLogger("app.auth")


class LoginRateLimiter:
    def __init__(
        self,
        max_attempts: int,
        window_seconds: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_attempts = max_attempts
        self._window_seconds = window_seconds
        self._clock = clock
        self._attempts: dict[str, deque[float]] = {}

    def check(self, key: str) -> None:
        now = self._clock()
        attempts = self._prune(key, now)
        if attempts and len(attempts) >= self._max_attempts:
            retry_after = math.ceil(self._window_seconds - (now - attempts[0]))
            raise RateLimitExceededError(retry_after)

    def record_failure(self, key: str) -> None:
        now = self._clock()
        attempts = self._prune(key, now)
        if attempts is None:
            attempts = deque()
            self._attempts[key] = attempts
        attempts.append(now)

    def reset(self, key: str) -> None:
        self._attempts.pop(key, None)

    def _prune(self, key: str, now: float) -> deque[float] | None:
        attempts = self._attempts.get(key)
        if attempts is None:
            return None

        cutoff = now - self._window_seconds
        while attempts and attempts[0] <= cutoff:
            attempts.popleft()

        if not attempts:
            self._attempts.pop(key, None)
            return None
        return attempts


class AuthService:
    def __init__(
        self,
        nav_client: NavClientProtocol,
        sessions: SessionManager,
        settings: Settings,
        companies: CompanyRegistry | None = None,
    ) -> None:
        self._nav = nav_client
        self._sessions = sessions
        self._settings = settings
        self._companies = companies
        self._limiter = LoginRateLimiter(
            max_attempts=settings.login_rate_limit_attempts,
            window_seconds=settings.login_rate_limit_window_seconds,
        )

    async def login(
        self,
        payload: LoginRequest,
        client_ip: str,
        company: Company | None = None,
    ) -> LoginData:
        company = company or (self._companies.default if self._companies else None)
        if company is None:
            raise InvalidCredentialsError()

        credentials = NavCredentials(
            username=payload.username,
            domain=payload.domain or company.default_domain,
            password=payload.password,
            company=company.id,
        )
        key = f"{client_ip}|{company.id}|{credentials.nav_identity.casefold()}"
        self._limiter.check(key)

        try:
            await self._nav.get_pending_approvals_count(credentials)
        except NavAuthenticationError as exc:
            self._limiter.record_failure(key)
            raise InvalidCredentialsError() from exc
        except NavAuthorizationError as exc:
            self._limiter.record_failure(key)
            raise UnauthorizedError(
                "Your account is not allowed to use this service"
            ) from exc

        self._limiter.reset(key)
        token, expires_in = self._sessions.create(credentials)
        return LoginData(
            access_token=token,
            expires_in=expires_in,
            identity=credentials.nav_identity,
            company=company.title,
            company_id=company.id,
        )

    async def logout(self, token: str) -> int:
        """End the NAV web sessions and revoke the API token.

        NAV cleanup is best effort: the local token is revoked even when NAV
        is unreachable, so the app can always sign out. The returned count is
        the number of other NAV sessions NAV stopped.
        """
        credentials = self._sessions.resolve(token)
        try:
            try:
                stopped = await self._nav.end_my_web_sessions(credentials)
            except AppError as exc:
                logger.warning(
                    "nav_logout_cleanup_failed",
                    extra={
                        "error_code": exc.error_code,
                        "identity": credentials.nav_identity,
                    },
                )
                return 0
            return max(0, stopped)
        finally:
            self._sessions.revoke(token)
