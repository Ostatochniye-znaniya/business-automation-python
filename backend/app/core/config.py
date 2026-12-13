from functools import lru_cache

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", env_ignore_empty=True
    )
    APP_NAME: str = "Остаточные знания — Московский Политех"
    APP_ENV: str = "development"
    DEBUG: bool = False
    API_PREFIX: str = "/api"
    DATABASE_URL: str = "mysql+asyncmy://knowledge:knowledge@localhost:3306/knowledge_app"
    DEV_USER_ID: int | None = Field(default=None, gt=0)
    DATABASE_LAYOUT: str = "python"
    AUTH_BASE: str = ""
    SERVICE_NAME: str = ""
    SHARED_SESSION_SECRET: SecretStr | None = None
    LOG_LEVEL: str = "INFO"
    DEMO_DATA: bool = False
    REPORT_STORAGE_DIR: str = "storage/reports"
    S3_ENDPOINT: str | None = None
    S3_BUCKET: str = "knowledgeapp-documents"
    S3_REGION: str = "us-east-1"
    S3_ACCESS_KEY: str | None = None
    S3_SECRET_KEY: SecretStr | None = None
    MAX_REPORT_BYTES: int = Field(default=20 * 1024 * 1024, ge=1024, le=100 * 1024 * 1024)
    SHARED_STUDENT_DIRECTORY_URL: str | None = None
    SHARED_AUTH_PROFILE_URL: str | None = None
    AUTH_INTROSPECTION_URL: str | None = None
    AUTH_INTROSPECTION_CLIENT_ID: str | None = None
    AUTH_INTROSPECTION_CLIENT_SECRET: str | None = None

    @field_validator("API_PREFIX")
    @classmethod
    def validate_api_prefix(cls, value: str) -> str:
        import re

        if not re.fullmatch(r"/[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*", value):
            raise ValueError("API_PREFIX must be an absolute path without a trailing slash")
        return value

    @field_validator("LOG_LEVEL")
    @classmethod
    def validate_log_level(cls, value: str) -> str:
        value = value.upper()
        if value not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError("Unsupported LOG_LEVEL")
        return value

    @field_validator("DATABASE_URL")
    @classmethod
    def validate_database_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        url = make_url(value)
        if url.drivername != "mysql+asyncmy" or not url.host or not url.database:
            raise ValueError("DATABASE_URL must use mysql+asyncmy with a host and database")
        return value

    @model_validator(mode="after")
    def validate_debug(self) -> "Settings":
        if self.APP_ENV == "production" and self.DEBUG:
            raise ValueError("DEBUG must be disabled in production")
        if self.DEMO_DATA and self.APP_ENV not in {"development", "test"}:
            raise ValueError("DEMO_DATA is only supported in development and test environments")
        if self.DEV_USER_ID is not None and self.APP_ENV not in {"development", "test"}:
            raise ValueError("DEV_USER_ID is only supported in development and test environments")
        if self.DATABASE_LAYOUT not in {"python", "ef"}:
            raise ValueError("Unknown database layout")
        if (
            self.DATABASE_LAYOUT == "ef"
            and self.DEMO_DATA
            and make_url(self.DATABASE_URL).host not in {"db", "localhost", "127.0.0.1"}
        ):
            raise ValueError("Demo fixtures require the standalone database")
        if self.DATABASE_LAYOUT == "ef" and self.APP_ENV == "production":
            if (
                not self.AUTH_BASE.startswith("https://")
                or not self.SERVICE_NAME
                or not (self.SHARED_AUTH_PROFILE_URL or self.AUTH_INTROSPECTION_URL)
            ):
                raise ValueError("Configure SSO for production")
        if (
            self.APP_ENV == "production"
            and self.DATABASE_LAYOUT == "ef"
            or self.SHARED_STUDENT_DIRECTORY_URL
        ) and (
            self.SHARED_SESSION_SECRET is None
            or len(self.SHARED_SESSION_SECRET.get_secret_value()) < 32
        ):
            raise ValueError("SHARED_SESSION_SECRET must contain at least 32 characters")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
