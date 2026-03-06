"""Orchestrator Agent - LangGraph-based entry point for the A2A system.

Uses a LangGraph StateGraph for declarative routing instead of a manual
dispatch loop. Each agent (Planner, Executor, Visualizer) is a node in
the graph; conditional edges handle intent-based routing, error recovery,
and re-visualize paths.

The LLM runtime inside each node remains the OpenAI SDK
(AsyncAzureOpenAI / AsyncOpenAI) — LangGraph only controls *who speaks
and in what order*.

Graph:
    START -> init -> planner --> executor --> visualizer --> finalize -> END
                        |            |                          ^
                        |            +-- (error) -> finalize ---+
                        |
                        +-- visualizer_only --> finalize -> END
                        |
                        +-- (greeting/help/clarification) -> END
"""

import logging
from typing import Any, AsyncGenerator

from openai import APIStatusError

from app.services.llm.base import LLMProvider

from ..base_agent import BaseA2AAgent
from ..registry import AgentRegistry, AgentContext, AgentResult
from ..graph import build_agent_graph, PipelineState

from .planner import PlannerAgent

logger = logging.getLogger(__name__)


def _build_initial_state(
    user_message: str,
    session_id: str,
    arcgis_token: str,
    session_context: dict[str, Any] | None,
) -> PipelineState:
    """Build initial PipelineState for a graph invocation."""
    return {
        "user_message": user_message,
        "session_id": session_id,
        "arcgis_token": arcgis_token,
        "session_context": session_context,
        "plan": None,
        "intent": "",
        "parameters": {},
        "agents_to_run": [],
        "pipeline_data": {},
        "narration_text": "",
        "actions": [],
        "visualization_config": None,
        "geo_data": None,
        "confidence_data": None,
        "error": None,
        "clarification": None,
        "memory": None,
    }


def _extract_result(state: dict[str, Any]) -> dict[str, Any]:
    """Extract the result dict from a final PipelineState."""
    return {
        "narration_text": state.get("narration_text", ""),
        "actions": state.get("actions", []),
        "visualization_config": state.get("visualization_config"),
        "geo_data": state.get("geo_data"),
        "confidence_data": state.get("confidence_data"),
        "intent": state.get("intent"),
        "error": state.get("error"),
        "clarification": state.get("clarification"),
    }


class OrchestratorAgent(BaseA2AAgent):
    """LangGraph-based orchestrator that coordinates agent execution.

    The compiled graph is built lazily on first use (async).
    All processing flows through the LangGraph — there is no manual
    dispatch loop or progress_callback.
    """

    def __init__(self, llm: LLMProvider, registry: AgentRegistry):
        super().__init__("orchestrator", llm)
        self.registry = registry
        self.planner = PlannerAgent(llm, registry)

        # Resolve agents from registry
        executor_entry = registry.get("executor")
        visualizer_entry = registry.get("visualizer")
        spatial_analyst_entry = registry.get("spatial_analyst")

        self._executor = executor_entry[0] if executor_entry else None
        self._executor_desc = executor_entry[1] if executor_entry else None
        self._visualizer = visualizer_entry[0] if visualizer_entry else None
        self._visualizer_desc = visualizer_entry[1] if visualizer_entry else None
        self._spatial_analyst = spatial_analyst_entry[0] if spatial_analyst_entry else None
        self._spatial_analyst_desc = spatial_analyst_entry[1] if spatial_analyst_entry else None

        # Graph is built lazily on first use (async)
        self._graph = None

    async def _get_graph(self):
        """Lazy-build the compiled LangGraph (async because node factories are async)."""
        if self._graph is None:
            self._graph = await build_agent_graph(
                planner=self.planner,
                executor=self._executor,
                executor_descriptor=self._executor_desc,
                visualizer=self._visualizer,
                visualizer_descriptor=self._visualizer_desc,
                registry=self.registry,
                spatial_analyst=self._spatial_analyst,
                spatial_analyst_descriptor=self._spatial_analyst_desc,
            )
        return self._graph

    async def run(self, ctx: AgentContext) -> AgentResult:
        """Unified entry point — delegates to process_user_message."""
        result = await self.process_user_message(
            user_message=ctx.user_message,
            session_id=ctx.memory.session_id,
            arcgis_token=ctx.arcgis_token,
            session_context=ctx.session_context,
        )
        return AgentResult(success=not result.get("error"), data=result)

    async def process_user_message(
        self,
        user_message: str,
        session_id: str,
        arcgis_token: str = "",
        session_context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Non-streaming entry point — runs the full graph and returns the result.

        Note: ``get_stream_writer()`` calls inside nodes are silently
        dropped when using ``ainvoke``.  For real-time progress events,
        use ``process_user_message_stream()`` instead.
        """
        initial_state = _build_initial_state(
            user_message, session_id, arcgis_token, session_context
        )

        try:
            graph = await self._get_graph()
            logger.info(f"[Orchestrator] Processing via LangGraph: {user_message[:50]}...")

            final_state = await graph.ainvoke(
                initial_state,
                {"run_name": f"agent-pipeline-{session_id}"},
            )

            return _extract_result(final_state)

        except APIStatusError as e:
            logger.exception(f"[Orchestrator] API error: {e}")
            if self._is_content_filter_error(e):
                return {
                    "error": str(e),
                    "narration_text": (
                        "El proveedor de IA filtró esta solicitud por su política de contenido. "
                        "Intenta reformular tu pregunta."
                    ),
                }
            return {
                "error": str(e),
                "narration_text": "Lo siento, ocurrió un error procesando tu solicitud.",
            }
        except Exception as e:
            logger.exception(f"[Orchestrator] Graph error: {e}")
            return {
                "error": str(e),
                "narration_text": "Lo siento, ocurrió un error procesando tu solicitud.",
            }

    async def process_user_message_stream(
        self,
        user_message: str,
        session_id: str,
        arcgis_token: str = "",
        session_context: dict[str, Any] | None = None,
    ) -> AsyncGenerator[tuple[str, Any], None]:
        """Streaming entry point — yields (mode, data) tuples.

        Uses ``stream_mode=["custom", "values"]`` so a single graph
        execution produces both:

        - ``("custom", {...})``  — real-time progress events from
          ``get_stream_writer()`` inside nodes.
        - ``("values", {...})``  — state snapshots after each node.
          The *last* ``"values"`` item is the final pipeline state.

        Usage in websocket.py::

            final_state = {}
            async for mode, data in orchestrator.process_user_message_stream(...):
                if mode == "custom":
                    await ws.send_json(data)  # progress
                elif mode == "values":
                    final_state = data        # keep latest
            result = _extract_result(final_state)
        """
        initial_state = _build_initial_state(
            user_message, session_id, arcgis_token, session_context
        )

        graph = await self._get_graph()
        logger.info(f"[Orchestrator] Streaming via LangGraph: {user_message[:50]}...")

        async for event in graph.astream(
            initial_state,
            {"run_name": f"agent-pipeline-{session_id}"},
            stream_mode=["custom", "values"],
        ):
            yield event
