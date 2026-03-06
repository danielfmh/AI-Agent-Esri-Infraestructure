"""Base interface for LLM providers."""

import json
import logging
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

logger = logging.getLogger(__name__)


@dataclass
class LLMUsage:
    """Token usage from an LLM call."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


@dataclass
class LLMResponse:
    """Full response from an LLM call including metadata."""

    content: str = ""
    finish_reason: str = "stop"
    usage: LLMUsage = field(default_factory=LLMUsage)


class LLMProvider(ABC):
    """Abstract base class for LLM providers.

    Tracks token usage via last_usage attribute updated after each call.
    """

    def __init__(self) -> None:
        self.last_usage: LLMUsage = LLMUsage()
        self.total_usage: LLMUsage = LLMUsage()

    @abstractmethod
    async def chat(
        self,
        messages: list[dict[str, str]],
        system_prompt: str | None = None,
        **kwargs: Any,
    ) -> str:
        """Send a chat request and get a complete response.

        Args:
            messages: List of message dicts with "role" and "content"
            system_prompt: Optional system prompt to prepend
            **kwargs: Additional provider-specific parameters

        Returns:
            The assistant's response text
        """
        pass

    @abstractmethod
    async def stream(
        self,
        messages: list[dict[str, str]],
        system_prompt: str | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[str]:
        """Stream a chat response.

        Args:
            messages: List of message dicts with "role" and "content"
            system_prompt: Optional system prompt to prepend
            **kwargs: Additional provider-specific parameters

        Yields:
            Response text chunks
        """
        pass

    def format_messages(
        self, messages: list[dict[str, str]], system_prompt: str | None = None
    ) -> list[dict[str, str]]:
        """Format messages with optional system prompt."""
        formatted = []
        if system_prompt:
            formatted.append({"role": "system", "content": system_prompt})
        formatted.extend(messages)
        return formatted

    def _track_usage(self, response: Any) -> LLMUsage:
        """Extract and track token usage from an API response."""
        usage = LLMUsage()
        if hasattr(response, "usage") and response.usage:
            usage = LLMUsage(
                prompt_tokens=response.usage.prompt_tokens or 0,
                completion_tokens=response.usage.completion_tokens or 0,
                total_tokens=response.usage.total_tokens or 0,
            )
            self.last_usage = usage
            self.total_usage.prompt_tokens += usage.prompt_tokens
            self.total_usage.completion_tokens += usage.completion_tokens
            self.total_usage.total_tokens += usage.total_tokens
        return usage

    def _check_finish_reason(self, response: Any) -> str:
        """Check finish_reason and log warnings for non-standard completions."""
        if not response.choices:
            return "unknown"
        finish_reason = response.choices[0].finish_reason or "stop"
        if finish_reason == "length":
            logger.warning(
                "LLM response truncated (finish_reason=length) — "
                "increase max_tokens or simplify prompt"
            )
        elif finish_reason == "content_filter":
            logger.warning("LLM response blocked by content filter (finish_reason=content_filter)")
        return finish_reason

    async def structured_output(
        self,
        messages: list[dict[str, str]],
        system_prompt: str | None = None,
        schema_hint: str | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Send a chat request expecting a JSON response.

        Uses OpenAI's native response_format=json_object for reliable JSON,
        with _extract_json() as safety net. Works with both Azure and Ollama.

        Args:
            messages: List of message dicts with "role" and "content"
            system_prompt: Optional system prompt (should include JSON instructions)
            schema_hint: Optional hint about expected JSON schema
            **kwargs: Additional provider-specific parameters

        Returns:
            Parsed JSON dictionary from the response
        """
        # Add JSON instruction if not present in system prompt
        json_prompt = system_prompt or ""
        if "JSON" not in json_prompt.upper():
            json_prompt += "\n\nRespond ONLY with valid JSON. No markdown, no explanation."

        # Use native JSON mode (supported by Azure OpenAI and Ollama)
        kwargs.setdefault("response_format", {"type": "json_object"})

        response = await self.chat(messages, system_prompt=json_prompt, **kwargs)
        return self._extract_json(response)

    def _extract_json(self, text: str) -> dict[str, Any]:
        """Extract JSON from LLM response text.

        Delegates to the unified extract_json_from_response utility which uses
        balanced brace parsing instead of greedy regex.

        Args:
            text: Raw LLM response text

        Returns:
            Parsed JSON dictionary, or empty dict if parsing fails
        """
        from app.utils.llm_helpers import extract_json_from_response
        return extract_json_from_response(text, fallback={})
