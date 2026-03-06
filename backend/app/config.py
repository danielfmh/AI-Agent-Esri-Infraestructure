"""Application configuration using Pydantic Settings."""

import logging
import secrets
from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_config_logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # App settings
    app_name: str = "Agente Geoespacial"
    app_version: str = "1.0.0"
    debug: bool = False

    # Server settings
    host: str = "0.0.0.0"
    port: int = 8000
    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:3000"]

    # LLM Provider settings
    llm_provider: Literal["azure", "ollama"] = "azure"

    # Azure OpenAI settings
    azure_openai_endpoint: str = ""
    azure_openai_api_key: str = ""
    azure_openai_deployment: str = "gpt-4"
    azure_openai_api_version: str = "2024-02-01"

    # Ollama settings (for future use)
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama2"

    # ArcGIS Enterprise settings
    arcgis_portal_url: str = ""
    arcgis_client_id: str = ""
    arcgis_client_secret: str = ""
    arcgis_redirect_uri: str = "http://localhost:5173/oauth/callback"
    arcgis_verify_ssl: bool = True  # Set to false for self-signed certs
    llm_verify_ssl: bool = True  # Set to false when corporate proxy intercepts HTTPS

    # Session settings
    session_secret_key: str = "change-this-secret-key-in-production"

    # Session signing secret (auto-generated if not set — WARN in production)
    session_signing_secret: str = ""

    # Redis state backend
    redis_url: str = "redis://localhost:6379/0"
    session_ttl_minutes: int = 60

    @model_validator(mode="after")
    def _ensure_secrets(self) -> "Settings":
        # Validate session_signing_secret
        if not self.session_signing_secret:
            if not self.debug:
                raise ValueError(
                    "SESSION_SIGNING_SECRET is required in production. "
                    "Set it in .env (e.g. SESSION_SIGNING_SECRET=$(python -c \"import secrets; print(secrets.token_hex(32))\")). "
                    "Use DEBUG=true to auto-generate an ephemeral secret for development."
                )
            self.session_signing_secret = secrets.token_hex(32)
            _config_logger.warning(
                "SESSION_SIGNING_SECRET not set — generated ephemeral secret. "
                "Sessions will NOT survive server restarts. "
                "Set SESSION_SIGNING_SECRET in .env for production."
            )
        # Validate session_secret_key
        if self.session_secret_key == "change-this-secret-key-in-production":
            if not self.debug:
                raise ValueError(
                    "SESSION_SECRET_KEY must be changed from default in production. "
                    "Set it in .env (e.g. SESSION_SECRET_KEY=$(python -c \"import secrets; print(secrets.token_hex(32))\"))."
                )
            _config_logger.warning(
                "SESSION_SECRET_KEY is using the default value. "
                "Change it in .env for production."
            )
        return self


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()
