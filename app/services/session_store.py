import hashlib
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass

from cryptography.fernet import Fernet, InvalidToken
from pydantic import SecretStr

from app.core.config import Settings
from app.core.exceptions import SessionExpiredError
from app.services.nav_soap_client import NavCredentials


@dataclass(slots=True)
class SessionRecord:
    username: str
    domain: str | None
    company: str
    encrypted_password: bytes
    created_at: float
    last_used_at: float
    absolute_expires_at: float


class SessionManager:
    def __init__(
        self,
        settings: Settings,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._fernet = Fernet(settings.session_encryption_key.get_secret_value())
        self._ttl_seconds = settings.session_ttl_seconds
        self._absolute_seconds = settings.session_absolute_seconds
        self._clock = clock
        self._sessions: dict[str, SessionRecord] = {}

    def create(self, credentials: NavCredentials) -> tuple[str, int]:
        now = self._clock()
        token = secrets.token_urlsafe(32)
        record = SessionRecord(
            username=credentials.username,
            domain=credentials.domain,
            company=credentials.company,
            encrypted_password=self._fernet.encrypt(
                credentials.password.get_secret_value().encode("utf-8")
            ),
            created_at=now,
            last_used_at=now,
            absolute_expires_at=now + self._absolute_seconds,
        )
        self._sessions[self._hash(token)] = record
        self._purge(now)
        return token, min(self._ttl_seconds, self._absolute_seconds)

    def resolve(self, token: str) -> NavCredentials:
        now = self._clock()
        token_hash = self._hash(token)
        record = self._sessions.get(token_hash)

        if record is None:
            raise SessionExpiredError()
        if self._is_expired(record, now):
            self._sessions.pop(token_hash, None)
            raise SessionExpiredError()

        try:
            password = self._fernet.decrypt(record.encrypted_password).decode("utf-8")
        except InvalidToken as exc:
            self._sessions.pop(token_hash, None)
            raise SessionExpiredError() from exc

        record.last_used_at = now
        self._purge(now)
        return NavCredentials(
            username=record.username,
            domain=record.domain,
            password=SecretStr(password),
            company=record.company,
        )

    def revoke(self, token: str) -> None:
        self._sessions.pop(self._hash(token), None)

    def remaining_seconds(self, token: str) -> int:
        record = self._sessions.get(self._hash(token))
        if record is None:
            return 0
        now = self._clock()
        if self._is_expired(record, now):
            return 0
        return max(
            0,
            int(min(record.last_used_at + self._ttl_seconds, record.absolute_expires_at) - now),
        )

    def _is_expired(self, record: SessionRecord, now: float) -> bool:
        idle_deadline = record.last_used_at + self._ttl_seconds
        return now >= idle_deadline or now >= record.absolute_expires_at

    def _purge(self, now: float) -> None:
        expired = [
            token_hash
            for token_hash, record in self._sessions.items()
            if self._is_expired(record, now)
        ]
        for token_hash in expired:
            self._sessions.pop(token_hash, None)

    @staticmethod
    def _hash(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()
