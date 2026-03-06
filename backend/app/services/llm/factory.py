"""Factory for creating LLM providers."""

import logging
import threading

from app.config import Settings, get_settings

from .azure import AzureOpenAIProvider
from .base import LLMProvider
from .ollama import OllamaProvider

logger = logging.getLogger(__name__)

# Module-level singleton
_llm_instance: LLMProvider | None = None
_llm_lock = threading.Lock()


def create_llm_provider(settings: Settings) -> LLMProvider:
    """Create an LLM provider based on configuration.

    Args:
        settings: Application settings

    Returns:
        Configured LLM provider instance

    Raises:
        ValueError: If provider is not configured correctly
    """
    provider = settings.llm_provider.lower()

    if provider == "azure":
        if not settings.azure_openai_endpoint or not settings.azure_openai_api_key:
            raise ValueError(
                "Azure OpenAI requires AZURE_OPENAI_ENDPOINT and AZURE_OPENAI_API_KEY"
            )

        logger.info("Creating Azure OpenAI provider")
        return AzureOpenAIProvider(
            endpoint=settings.azure_openai_endpoint,
            api_key=settings.azure_openai_api_key,
            deployment=settings.azure_openai_deployment,
            api_version=settings.azure_openai_api_version,
        )

    elif provider == "ollama":
        logger.info(f"Creating Ollama provider: {settings.ollama_model}")
        return OllamaProvider(
            base_url=settings.ollama_base_url,
            model=settings.ollama_model,
        )

    else:
        raise ValueError(f"Unknown LLM provider: {provider}")


def get_llm_provider() -> LLMProvider:
    """Get or create the singleton LLM provider.

    Returns the cached instance on subsequent calls, avoiding
    per-request overhead of creating new HTTP clients.
    """
    global _llm_instance
    if _llm_instance is None:
        with _llm_lock:
            if _llm_instance is None:
                _llm_instance = create_llm_provider(get_settings())
    return _llm_instance


def reset_llm_provider() -> None:
    """Reset the singleton (for testing)."""
    global _llm_instance
    _llm_instance = None
