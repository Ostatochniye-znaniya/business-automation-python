"""Read the identity provider's authenticated profile using the presented token."""

from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.core.config import get_settings
from app.core.security import authenticate_token


class IdentityProfile(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str = Field(min_length=1, max_length=128)
    email: str | None = Field(default=None, max_length=255, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    name: str | None = Field(default=None, max_length=255)
    surname: str | None = Field(default=None, max_length=255)
    patronymic: str | None = Field(default=None, max_length=255)

    @field_validator("email", mode="before")
    @classmethod
    def empty_email(cls, value):
        return None if isinstance(value, str) and not value.strip() else value

    @property
    def full_name(self) -> str:
        return " ".join(part for part in (self.surname, self.name, self.patronymic) if part)[:255]


async def fetch_identity(token: str) -> IdentityProfile:
    settings = get_settings()
    profile_url = settings.SHARED_AUTH_PROFILE_URL
    if not profile_url:
        identity = await authenticate_token(token)
        return IdentityProfile(id=identity.external_id)

    url = urlsplit(profile_url)
    if url.scheme != "https" or not url.hostname or url.username or url.password or url.fragment:
        raise HTTPException(503, "Некорректный адрес профиля SSO")
    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
            response = await client.get(profile_url, headers={"Authorization": f"Bearer {token}"})
        if response.status_code in {401, 403}:
            raise HTTPException(401, "Войдите в систему заново")
        response.raise_for_status()
        return IdentityProfile.model_validate(response.json())
    except (httpx.HTTPError, ValidationError, ValueError) as exc:
        raise HTTPException(502, "Не удалось получить подтверждённый профиль SSO") from exc
