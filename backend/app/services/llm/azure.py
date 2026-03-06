"""Azure OpenAI LLM provider implementation."""

import logging
from typing import Any, AsyncIterator

import httpx
from httpx import Timeout
from openai import AsyncAzureOpenAI

from app.config import get_settings
from .base import LLMProvider

logger = logging.getLogger(__name__)


class AzureOpenAIProvider(LLMProvider):
    """Azure OpenAI implementation of LLM provider."""

    def __init__(
        self,
        endpoint: str,
        api_key: str,
        deployment: str,
        api_version: str = "2024-02-01",
    ):
        """Initialize Azure OpenAI provider.

        Args:
            endpoint: Azure OpenAI endpoint URL
            api_key: API key for authentication
            deployment: Deployment name (e.g., "gpt-4")
            api_version: API version to use
        """
        super().__init__()
        self.endpoint = endpoint
        self.api_key = api_key
        self.deployment = deployment
        self.api_version = api_version

        # Create async client with automatic retry on rate limits (429)
        # and per-request timeout configuration
        _http_client = httpx.AsyncClient(
            verify=get_settings().llm_verify_ssl,
            timeout=Timeout(
                timeout=120.0,
                connect=10.0,
                read=120.0,
                write=10.0,
            ),
        )
        self.client = AsyncAzureOpenAI(
            azure_endpoint=endpoint,
            api_key=api_key,
            api_version=api_version,
            max_retries=3,
            http_client=_http_client,
        )

        logger.info(f"Azure OpenAI provider initialized: {deployment}")

    async def chat(
        self,
        messages: list[dict[str, str]],
        system_prompt: str | None = None,
        **kwargs: Any,
    ) -> str:
        """Send a chat request to Azure OpenAI."""
        formatted_messages = self.format_messages(messages, system_prompt)

        create_kwargs: dict[str, Any] = {
            "model": self.deployment,
            "messages": formatted_messages,
            "temperature": kwargs.get("temperature", 0.7),
            "max_tokens": kwargs.get("max_tokens", 2000),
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
        """Stream a chat response from Azure OpenAI."""
        formatted_messages = self.format_messages(messages, system_prompt)

        stream = await self.client.chat.completions.create(
            model=self.deployment,
            messages=formatted_messages,
            temperature=kwargs.get("temperature", 0.7),
            max_tokens=kwargs.get("max_tokens", 2000),
            stream=True,
        )

        async for chunk in stream:
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content
