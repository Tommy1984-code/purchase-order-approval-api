import re
from typing import Literal

from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator

_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f]")


class LoginRequest(BaseModel):
    domain: str | None = Field(default=None, max_length=100)
    username: str = Field(min_length=1, max_length=100)
    password: SecretStr

    @field_validator("username", "domain")
    @classmethod
    def validate_identity_part(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("must not be empty")
        if _CONTROL_CHARACTERS.search(cleaned):
            raise ValueError("contains invalid characters")
        return cleaned

    @model_validator(mode="after")
    def validate_password(self) -> "LoginRequest":
        password = self.password.get_secret_value()
        if not password:
            raise ValueError("password must not be empty")
        if len(password) > 256:
            raise ValueError("password is too long")
        return self

    @property
    def identity(self) -> str:
        if "\\" in self.username or "@" in self.username:
            return self.username
        if self.domain:
            return f"{self.domain}\\{self.username}"
        return self.username


class LoginData(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    identity: str
    company: str = ""
    company_id: str = ""
