"""Ollama LLM provider implementation for local models."""

import logging
from typing import Any, AsyncIterator

import httpx
from httpx import Timeout
from openai import AsyncOpenAI

from app.config import get_settings

from .base import LLMProvider

logger = logging.getLogger(__name__)


class OllamaProvider(LLMProvider):
    """Ollama implementation of LLM provider for local LLMs."""

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
    ):
        """Initialize Ollama provider.

        Args:
            base_url: Ollama server URL (defaults to settings.ollama_base_url)
            model: Model name to use (defaults to settings.ollama_model)
        """
        super().__init__()
        settings = get_settings()
        self.base_url = (base_url or settings.ollama_base_url).rstrip("/")
        self.model = model or settings.ollama_model

        # Use OpenAI-compatible endpoint with automatic retries and timeout
        self.client = AsyncOpenAI(
            base_url=f"{self.base_url}/v1",
            api_key="ollama",
            max_retries=2,
            timeout=Timeout(
                timeout=180.0,  # Local models can be slower
                connect=10.0,
                read=180.0,
                write=10.0,
            ),
        )

        logger.info(f"Ollama provider initialized: {self.model} at {self.base_url}")

    async def chat(
        self,
        messages: list[dict[str, str]],
        system_prompt: str | None = None,
        **kwargs: Any,
    ) -> str:
        """Send a chat request to Ollama."""
        formatted_messages = self.format_messages(messages, system_prompt)

        create_kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": formatted_messages,
            "temperature": kwargs.get("temperature", 0.3),
        }

        # Pass response_format for JSON mode when requested
        if "response_format" in kwargs:
            create_kwargs["response_format"] = kwargs["response_format"]

        response = await self.client.chat.completions.create(**create_kwargs)

        # Track token usage and check finish reason
        usage = self._track_usage(response)
        finish_reason = self._check_finish_reason(response)

        if usage.total_tokens > 0:
            logger.debug(
                f"Tokens: {usage.prompt_tokens}in/{usage.completion_tokens}out"
                f"={usage.total_tokens} (finish: {finish_reason})"
            )

        return response.choices[0].message.content or ""

    async def stream(
        self,
        messages: list[dict[str, str]],
        system_prompt: str | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[str]:
        """Stream a chat response from Ollama."""
        formatted_messages = self.format_messages(messages, system_prompt)

        stream = await self.client.chat.completions.create(
            model=self.model,
            messages=formatted_messages,
            temperature=kwargs.get("temperature", 0.3),
            stream=True,
        )

        async for chunk in stream:
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content

    async def check_health(self) -> bool:
        """Check if Ollama server is available."""
        try:
            async with httpx.AsyncClient(base_url=self.base_url, timeout=10.0) as http:
                response = await http.get("/api/tags")
                return response.status_code == 200
        except Exception:
            return False

    async def list_models(self) -> list[str]:
        """List available models on the Ollama server."""
        try:
            async with httpx.AsyncClient(base_url=self.base_url, timeout=10.0) as http:
                response = await http.get("/api/tags")
                response.raise_for_status()
                data = response.json()
                return [model["name"] for model in data.get("models", [])]
        except Exception as e:
            logger.error(f"Error listing Ollama models: {e}")
            return []
