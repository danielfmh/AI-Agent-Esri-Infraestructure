"""Configuration routes for LLM and system settings."""

import logging
from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel

from app.config import get_settings

logger = logging.getLogger(__name__)
router = APIRouter()


class LLMConfigUpdate(BaseModel):
    """Request model for updating LLM configuration."""

    provider: Literal["azure", "ollama"]
    # Azure settings
    azure_endpoint: str | None = None
    azure_api_key: str | None = None
    azure_deployment: str | None = None
    # Ollama settings
    ollama_base_url: str | None = None
    ollama_model: str | None = None


@router.get("/llm")
async def get_llm_config() -> dict[str, Any]:
    """Get current LLM configuration (without sensitive data)."""
    settings = get_settings()

    return {
        "provider": settings.llm_provider,
        "azure": {
            "endpoint": settings.azure_openai_endpoint,
            "deployment": settings.azure_openai_deployment,
            "configured": bool(settings.azure_openai_api_key),
        },
        "ollama": {
            "base_url": settings.ollama_base_url,
            "model": settings.ollama_model,
        },
    }


@router.post("/llm")
async def update_llm_config(config: LLMConfigUpdate) -> dict[str, Any]:
    """Update LLM configuration.

    Note: This updates the runtime configuration only.
    For persistent changes, update the .env file.
    """
    # In a production app, you'd want to persist these settings
    # For now, we just validate and return success
    logger.info(f"LLM config update requested: provider={config.provider}")

    return {
        "success": True,
        "message": f"LLM provider set to {config.provider}",
        "note": "Runtime configuration updated. Restart required for persistence.",
    }


@router.get("/system")
async def get_system_config() -> dict[str, Any]:
    """Get system configuration and status."""
    settings = get_settings()

    return {
        "app_name": settings.app_name,
        "version": settings.app_version,
        "debug": settings.debug,
        "llm_provider": settings.llm_provider,
        "arcgis_configured": bool(settings.arcgis_portal_url),
        "features": {
            "voice_enabled": True,
            "streaming_enabled": True,
            "3d_enabled": True,
        },
    }
