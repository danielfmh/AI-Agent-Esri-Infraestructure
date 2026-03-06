"""Base class for A2A agents.

================================================================================
                           BASE A2A AGENT
================================================================================

Clase base abstracta de la que heredan todos los agentes A2A.

PRINCIPIOS DE DISEÑO:

    ╔═══════════════════════════════════════════════════════════════════════╗
    ║  CADA AGENTE DEBE:                                                    ║
    ║  • Implementar run() con firma unificada (AgentContext → AgentResult) ║
    ║  • Usar llm_structured() para decisiones (NO hardcodear)             ║
    ║  • Registrar decisiones con record_decision()                         ║
    ║  • Cargar prompts desde archivos (load_prompt())                     ║
    ║                                                                       ║
    ║  MÉTODOS CLAVE:                                                       ║
    ║  • run(): Punto de entrada estandarizado (AgentContext → AgentResult) ║
    ║  • llm_structured(): Llamada LLM que retorna JSON                    ║
    ║  • record_decision(): Guarda decisión en SharedMemory                ║
    ║  • load_prompt(): Carga prompt desde archivo .txt                    ║
    ╚═══════════════════════════════════════════════════════════════════════╝

FLUJO TÍPICO DE UN AGENTE:
    ```python
    async def run(self, ctx: AgentContext) -> AgentResult:
        # 1. Cargar prompt del sistema
        system_prompt = self.load_prompt("mi_agente")

        # 2. Construir contexto para LLM
        context = f"Usuario: {ctx.user_message}\\nDatos: {data}"

        # 3. LLM decide (NO hardcodear)
        decision = await self.llm_structured(system_prompt, context)

        # 4. Registrar decisión en memoria
        self.record_decision(
            memory=ctx.memory,
            decision_type="mi_decision",
            input_context=ctx.user_message,
            output=decision,
            reasoning=decision.get("reasoning", "")
        )

        # 5. Retornar resultado estandarizado
        return AgentResult(success=True, data=decision)
    ```
"""

import asyncio
import json
import logging
import re
from abc import ABC, abstractmethod
from typing import Any

from openai import APIStatusError, AuthenticationError

from app.services.llm.base import LLMProvider

from .memory import SharedMemory, AgentDecision
from .registry import AgentContext, AgentResult

logger = logging.getLogger(__name__)


class BaseA2AAgent(ABC):
    """Abstract base class for A2A agents.

    Each agent:
    - Has a unique name
    - Implements run() with unified signature (AgentContext → AgentResult)
    - Can read/write to SharedMemory
    - Uses LLM for all decisions (no hardcoding)
    """

    def __init__(self, name: str, llm: LLMProvider):
        self.name = name
        self.llm = llm

    @abstractmethod
    async def run(self, ctx: AgentContext) -> AgentResult:
        """Unified entry point for agent execution.

        Args:
            ctx: AgentContext with user_message, plan_parameters, memory,
                 pipeline_data, arcgis_token, session_context

        Returns:
            AgentResult with success, data, error, narration
        """
        pass

    def record_decision(
        self,
        memory: SharedMemory,
        decision_type: str,
        input_context: str,
        output: dict[str, Any],
        reasoning: str,
    ) -> None:
        """Record a decision in shared memory."""
        decision = AgentDecision(
            agent=self.name,
            decision_type=decision_type,
            input_context=input_context,
            output=output,
            reasoning=reasoning,
        )
        memory.add_decision(decision)

    async def llm_decide(
        self,
        system_prompt: str,
        user_prompt: str,
        memory: SharedMemory | None = None,
    ) -> str:
        """Make an LLM call for decision making.

        Args:
            system_prompt: System prompt with instructions
            user_prompt: User message / context
            memory: Optional memory for context injection

        Returns:
            LLM response text
        """
        messages = [{"role": "user", "content": user_prompt}]
        response = await self.llm.chat(messages, system_prompt=system_prompt)
        return response

    async def llm_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        schema_hint: str | None = None,
    ) -> dict[str, Any]:
        """Make an LLM call expecting JSON response.

        Delegates to LLMProvider.structured_output() which uses native
        response_format=json_object for reliable JSON output.

        Args:
            system_prompt: System prompt with JSON schema instructions
            user_prompt: User message / context
            schema_hint: Optional hint about expected schema

        Returns:
            Parsed JSON dict from LLM response
        """
        # === LLM INPUT LOGGING (concise) ===
        logger.info(f"[{self.name}] LLM Call - System: {len(system_prompt)} chars, User: {len(user_prompt)} chars")
        logger.debug(f"[{self.name}] User prompt: {user_prompt[:500]}...")

        messages = [{"role": "user", "content": user_prompt}]

        try:
            result = await asyncio.wait_for(
                self.llm.structured_output(
                    messages, system_prompt=system_prompt, schema_hint=schema_hint
                ),
                timeout=60.0,
            )
        except asyncio.TimeoutError:
            logger.error(f"[{self.name}] LLM call timed out after 60s")
            return {"_error": "timeout", "_timeout": True}
        except APIStatusError as e:
            if self._is_content_filter_error(e):
                logger.warning(f"[{self.name}] Content filter triggered, retrying with reduced context...")
                response = await self._retry_with_reduced_context(
                    system_prompt, user_prompt
                )
                result = self.extract_json(response)
            else:
                raise
        except AuthenticationError:
            logger.error(f"[{self.name}] Authentication error — check API key/endpoint")
            raise

        # Token usage logging
        usage = self.llm.last_usage
        usage_str = f" [{usage.prompt_tokens}in/{usage.completion_tokens}out={usage.total_tokens}tok]" if usage.total_tokens > 0 else ""

        # === LLM OUTPUT LOGGING (only parsed JSON) ===
        if result:
            logger.info(f"[{self.name}] LLM Response{usage_str}: {json.dumps(result, ensure_ascii=False)[:500]}")
        else:
            logger.warning(f"[{self.name}] LLM returned empty/invalid JSON{usage_str}")

        return result

    @staticmethod
    def _is_content_filter_error(error: Exception) -> bool:
        """Check if an error is an Azure content filter rejection.

        Uses SDK exception attributes when available, falls back to string matching.
        """
        # Check SDK-specific attributes first
        if isinstance(error, APIStatusError):
            error_body = getattr(error, "body", None)
            if isinstance(error_body, dict):
                code = error_body.get("error", {}).get("code", "")
                if code == "content_filter":
                    return True
        # Fallback to string matching for other providers
        error_str = str(error)
        return "content_filter" in error_str or "content management policy" in error_str

    async def _retry_with_reduced_context(
        self, system_prompt: str, user_prompt: str
    ) -> str:
        """Retry LLM call with reduced context to avoid content filter.

        Strips conversation history and map context sections from the
        system prompt, keeping only the core instructions.
        """
        # Remove sections that may contain triggering field names
        reduced_prompt = re.sub(
            r"## Historial de Conversación\n.*?(?=\n## |\Z)",
            "", system_prompt, flags=re.DOTALL
        )
        reduced_prompt = re.sub(
            r"## Estado del Mapa\n.*?(?=\n## |\Z)",
            "", reduced_prompt, flags=re.DOTALL
        )
        reduced_prompt = re.sub(
            r"\*\*Historial de conversación reciente:\*\*\n.*?(?=\n\*\*|\n---|\n##|\Z)",
            "", reduced_prompt, flags=re.DOTALL
        )

        logger.info(
            f"[{self.name}] Reduced prompt from {len(system_prompt)} to "
            f"{len(reduced_prompt)} chars"
        )

        messages = [{"role": "user", "content": user_prompt}]
        return await self.llm.chat(messages, system_prompt=reduced_prompt)

    def extract_json(self, text: str) -> dict[str, Any]:
        """Extract JSON from LLM response text.

        Delegates to the unified extract_json_from_response utility which uses
        balanced brace parsing instead of greedy regex.
        """
        from app.utils.llm_helpers import extract_json_from_response
        return extract_json_from_response(text, fallback={})

    def load_prompt(self, prompt_name: str) -> str:
        """Load a prompt from the prompts directory.

        Args:
            prompt_name: Name of the prompt file (without .txt extension)

        Returns:
            Prompt text content
        """
        import os
        prompt_dir = os.path.join(os.path.dirname(__file__), "prompts")
        prompt_path = os.path.join(prompt_dir, f"{prompt_name}.txt")

        try:
            with open(prompt_path, "r", encoding="utf-8") as f:
                return f.read()
        except FileNotFoundError:
            logger.warning(f"Prompt file not found: {prompt_path}")
            return ""

    def format_prompt(self, prompt_template: str, **kwargs: Any) -> str:
        """Format a prompt template with variables.

        Args:
            prompt_template: Template with {variable} placeholders
            **kwargs: Variables to substitute

        Returns:
            Formatted prompt
        """
        for key, value in kwargs.items():
            placeholder = "{" + key + "}"
            if placeholder in prompt_template:
                prompt_template = prompt_template.replace(placeholder, str(value or ""))
        return prompt_template
