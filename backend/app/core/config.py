from typing import Annotated

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "TERANGA ASSIST API"
    app_env: str = "development"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"
    database_url: str = "sqlite:///./teranga_assist.db"
    jwt_secret_key: str = "dev-only-change-this-secret-before-production"
    jwt_access_token_expire_minutes: int = 15
    cors_origins: Annotated[list[str], NoDecode] = []
    refresh_token_expire_days: int = 7
    cookie_secure: bool = False
    cookie_samesite: str = "lax"
    log_level: str = "INFO"

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value):
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("log_level")
    @classmethod
    def normalize_log_level(cls, value: str) -> str:
        value = value.upper()
        if value not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError("LOG_LEVEL doit être DEBUG, INFO, WARNING, ERROR ou CRITICAL")
        return value

    @field_validator("jwt_secret_key")
    @classmethod
    def validate_secret(cls, value: str) -> str:
        if len(value) < 32:
            raise ValueError("JWT_SECRET_KEY doit contenir au moins 32 caractères")
        return value

    @model_validator(mode="after")
    def validate_production(self):
        if self.app_env == "production" and (
            self.jwt_secret_key == "dev-only-change-this-secret-before-production"
            or self.debug
            or not self.cookie_secure
            or not self.database_url.startswith("mysql+pymysql://")
        ):
            raise ValueError(
                "La production exige MySQL, un secret JWT sûr, DEBUG=false et COOKIE_SECURE=true"
            )
        return self


settings = Settings()
