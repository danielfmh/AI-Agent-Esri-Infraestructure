"""Planner Agent - Analyzes user intent and creates execution plans.

================================================================================
                              PLANNER AGENT
================================================================================

RESPONSABILIDAD:
    Analizar la intención del usuario y crear un plan de ejecución para los
    demás agentes. Es el "cerebro" que decide QUÉ hacer antes de hacerlo.

FUNCIONES PRINCIPALES:
    • Analizar el mensaje del usuario en contexto de conversación
    • Detectar solicitudes vagas y pedir clarificación
    • Crear planes de ejecución con parámetros para downstream agents
    • Mapear lenguaje natural a estructuras de query ArcGIS

PRINCIPIOS (recordatorio para futuras modificaciones):

    ╔═══════════════════════════════════════════════════════════════════════╗
    ║  NO HARDCODEAR:                                                       ║
    ║  • Lista fija de intenciones ("query", "visualize", etc.)            ║
    ║  • Mapeos keyword → layer_type                                        ║
    ║  • Reglas de clarificación rígidas                                    ║
    ║                                                                       ║
    ║  COMPORTAMIENTO PROACTIVO - PEDIR CLARIFICACIÓN:                      ║
    ║  • Si "muéstrame datos" sin especificar → PREGUNTAR qué datos        ║
    ║  • Si múltiples capas posibles → OFRECER opciones                    ║
    ║  • Si "visualiza por X" sin campo → PREGUNTAR qué campo              ║
    ║  • Si solicitud muy corta/vaga → CLARIFICAR antes de ejecutar        ║
    ╚═══════════════════════════════════════════════════════════════════════╝

FLUJO DE DECISIÓN:
    ```
    Usuario: "Muéstrame algo"
                │
                ▼
    ┌─────────────────────────┐
    │ ¿Solicitud clara?       │──── NO ────► Retornar clarificación
    └────────────┬────────────┘              con opciones específicas
                 │
                YES
                 │
                 ▼
    ┌─────────────────────────┐
    │ LLM analiza intención   │
    │ y genera plan           │
    └────────────┬────────────┘
                 │
                 ▼
    Retornar: {
        intent: "...",
        agents: ["executor", "visualizer"],
        parameters: {...}
    }
    ```

EJEMPLO DE CLARIFICACIÓN:
    ```python
    # Usuario dice: "muéstrame datos"
    return {
        "needs_clarification": True,
        "clarification": {
            "message": "¿Qué datos quieres ver?",
            "options": ["Incidentes activos", "Hospitales", "Infraestructura"],
            "partial_understanding": "Quieres visualizar datos en el mapa",
            "can_skip": False,
        }
    }
    ```

EJEMPLO DE PLAN COMPLETO:
    ```python
    # Usuario dice: "Muéstrame los incidentes críticos de esta semana"
    return {
        "intent": "query_and_visualize",
        "agents": ["executor", "visualizer"],
        "parameters": {
            "layer_type": "incidentes",
            "filters": {
                "severity": "critico",
                "date_range": "this_week"
            },
            "visualization_hint": "destacar por severidad"
        },
        "reasoning": "Usuario quiere ver incidentes filtrados por severidad y fecha"
    }
    ```
"""

import json
import logging
from typing import Any

from app.services.llm.base import LLMProvider

from ..base_agent import BaseA2AAgent
from ..registry import AgentContext, AgentResult, AgentRegistry
from ..memory import SharedMemory

logger = logging.getLogger(__name__)


class PlannerAgent(BaseA2AAgent):
    """Plans execution based on user intent analysis.

    This agent:
    1. Analyzes the user's message in context
    2. Detects vague requests and asks for clarification
    3. Creates execution plans for downstream agents
    """

    def __init__(self, llm: LLMProvider, registry: AgentRegistry | None = None):
        super().__init__("planner", llm)
        self.registry = registry

    async def run(self, ctx: AgentContext) -> AgentResult:
        """Unified entry point - Planner is called separately from the pipeline."""
        result = await self.plan(
            user_message=ctx.user_message,
            memory=ctx.memory,
            session_context=ctx.session_context,
        )
        return AgentResult(success=True, data=result)

    async def plan(
        self,
        user_message: str,
        memory: SharedMemory,
        session_context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create an execution plan for a user message.

        Uses a SINGLE LLM call that returns either a plan OR clarification request.
        This reduces LLM calls by 50% compared to separate clarification check.

        Args:
            user_message: The user's input message
            memory: Shared memory with context
            session_context: Optional session context

        Returns:
            Plan dict with intent, agents, parameters, or clarification request
        """
        # Build context for LLM
        context = self._build_context(memory, session_context)

        # Load and format the system prompt
        system_prompt = self.load_prompt("planner")

        # Auto-generate available agents section from registry
        available_agents = ""
        if self.registry:
            available_agents = self.registry.build_planner_prompt_section()

        system_prompt = self.format_prompt(
            system_prompt,
            conversation_history=context.get("conversation_history", ""),
            map_context=context.get("map_context", ""),
            available_services=context.get("available_services", ""),
            selected_layer_info=context.get("selected_layer_info", ""),
            last_query_context=context.get("last_query_context", "No hay consulta previa."),
            available_agents=available_agents,
        )

        # Single LLM call - returns plan OR clarification
        user_prompt = f"Analiza esta solicitud y genera el plan de ejecución:\n\n{user_message}"

        logger.info(f"[Planner] ════════════════════════════════════════════════════════")
        logger.info(f"[Planner] 📋 PLANNING REQUEST")
        logger.info(f"[Planner] User message: {user_message}")
        logger.info(f"[Planner] Services available: {len(context.get('service_keys', []))}")

        try:
            plan = await self.llm_structured(system_prompt, user_prompt)
        except Exception as e:
            logger.error(f"[Planner] LLM call failed: {e}. Returning fallback plan.")
            return {
                "intent": "help",
                "agents": [],
                "parameters": {},
                "narration": "Lo siento, ocurrió un error al procesar tu solicitud. Por favor intenta de nuevo.",
                "confidence": 0.0,
            }

        # Check if LLM returned clarification request instead of plan
        if plan.get("needs_clarification"):
            logger.info(f"[Planner] ⚠️ Clarification needed: {plan.get('message', '')[:50]}...")
            return {
                "needs_clarification": True,
                "clarification": {
                    "message": plan.get("message", "Necesito más información."),
                    "questions": plan.get("questions", []),
                    "partial_understanding": plan.get("partial_understanding"),
                    "can_skip": False,
                },
            }

        # Validate and normalize the plan
        plan = self._normalize_plan(plan)

        # Record the decision
        self.record_decision(
            memory=memory,
            decision_type="execution_plan",
            input_context=user_message,
            output=plan,
            reasoning=plan.get("reasoning", ""),
        )

        logger.info(f"[Planner] ✅ PLAN RESULT:")
        logger.info(f"[Planner]    Intent: {plan.get('intent')}")
        logger.info(f"[Planner]    Agents: {plan.get('agents')}")
        logger.info(f"[Planner]    Parameters: {json.dumps(plan.get('parameters', {}), ensure_ascii=False)}")
        logger.info(f"[Planner] ════════════════════════════════════════════════════════")

        return plan

    def _build_context(
        self,
        memory: SharedMemory,
        session_context: dict[str, Any] | None,
    ) -> dict[str, Any]:
        """Build context dict for prompt formatting."""
        context = {
            "conversation_history": "",
            "map_context": "",
            "available_services": "",
            "service_keys": [],
            "service_names": [],
            "selected_layer_info": "",
            "last_query_context": "",
        }

        # From session context (if provided by SessionFacade)
        if session_context:
            context["conversation_history"] = session_context.get("conversation_history", "")
            context["map_context"] = session_context.get("map_context", "")
            context["available_services"] = session_context.get("available_services", "")
            context["service_keys"] = session_context.get("service_keys", [])
            context["service_names"] = session_context.get("service_names", [])
            context["selected_layer_info"] = session_context.get("selected_layer_info", "")

        # Supplement with memory data
        if not context["conversation_history"] and memory.messages:
            context["conversation_history"] = memory.get_conversation_context()

        if not context["selected_layer_info"]:
            selected = memory.get_selected_layer()
            if selected:
                context["selected_layer_info"] = (
                    f"Capa: {selected.layer_type}, "
                    f"Filtro: {selected.definition_expression}, "
                    f"Features: {selected.feature_count}"
                )

        # Multi-turn: include last query context
        last_query_ctx = memory.get_last_visualization_context()
        if last_query_ctx:
            context["last_query_context"] = last_query_ctx

        return context

    def _normalize_plan(self, plan: dict[str, Any]) -> dict[str, Any]:
        """Normalize and validate the execution plan."""
        # Ensure required fields exist
        if "intent" not in plan:
            plan["intent"] = "query"

        if "agents" not in plan:
            # Default agents based on intent (English canonical names)
            defaults = {
                "greeting": [],
                "help": [],
                "query": ["executor"],
                "visualize": ["visualizer"],
                "navigate": ["visualizer"],
                "analyze": ["executor", "visualizer"],
                "both": ["executor", "visualizer"],
            }
            plan["agents"] = defaults.get(plan["intent"], ["executor", "visualizer"])

        if "parameters" not in plan:
            plan["parameters"] = {}

        # Resolve aliases via registry (e.g. "consultor" → "executor")
        if self.registry:
            plan["agents"] = [self.registry.resolve_alias(a) for a in plan["agents"]]
        else:
            # Fallback normalization without registry
            plan["agents"] = [
                "executor" if a in ("executor", "consultor") else
                "visualizer" if a in ("visualizer", "visualizador") else a
                for a in plan["agents"]
            ]

        return plan
