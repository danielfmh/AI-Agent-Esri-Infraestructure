"""LangGraph orchestration graph for the A2A pipeline.

Defines the state, nodes, routing functions, and compiled graph that replace
the manual dispatch loop in the Orchestrator.

Architecture:
    LangGraph  = transit (who speaks, in what order, under what condition)
    OpenAI SDK = pilot  (how each node reasons when it's its turn)

Graph:
    START -> init -> planner --> executor --> visualizer --> finalize -> END
                        |            |                          ^
                        |            +-- spatial (subgraph) ----+
                        |            |                          |
                        |            +-- (error) -> finalize ---+
                        |
                        +-- spatial (subgraph) --> visualizer --> finalize -> END
                        |
                        +-- visualizer_only --> finalize -> END
                        |
                        +-- (greeting/help/clarification) -> END

Spatial subgraph (plan → validate → execute):
    sa_plan → sa_validate → [route]
                               ├─ sa_execute → sa_enrich → END
                               ├─ sa_replan → sa_plan (loop, max 2)
                               └─ sa_error → END
"""

import logging
import operator
from typing import Annotated, Any, Literal

from typing_extensions import TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import StateGraph, START, END
from langgraph.graph.state import CompiledStateGraph

from .registry import AgentRegistry, AgentContext, AgentResult
from .memory import SharedMemory, QueryResult, get_memory_store

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

class PipelineState(TypedDict):
    """Full state flowing through the LangGraph pipeline."""

    # --- Input ---
    user_message: str
    session_id: str
    arcgis_token: str
    session_context: dict | None

    # --- Planner output ---
    plan: dict | None
    intent: str
    parameters: dict
    agents_to_run: list[str]

    # --- Pipeline data (accumulated outputs from agents) ---
    pipeline_data: dict

    # --- Result accumulators ---
    narration_text: str
    actions: Annotated[list[dict], operator.add]  # Reducer: parallel merge
    visualization_config: dict | None
    geo_data: dict | None

    # --- Confidence ---
    confidence_data: dict | None

    # --- Control flow ---
    error: str | None
    clarification: dict | None

    # --- Memory reference (in-process, no checkpointing needed) ---
    memory: Any  # SharedMemory instance


class SpatialSubgraphState(TypedDict):
    """State for the spatial analysis subgraph (plan → validate → execute)."""

    # Shared keys (mapped from/to PipelineState)
    user_message: str
    parameters: dict
    memory: Any
    pipeline_data: dict
    arcgis_token: str
    session_context: dict | None
    geo_data: dict | None
    narration_text: str
    confidence_data: dict | None
    error: str | None

    # Internal keys (subgraph only)
    sa_chain: list[dict] | None
    sa_decision: dict | None
    sa_resolved_urls: dict
    sa_resolved_metadata: dict
    sa_validation_feedback: str | None
    sa_retry_count: int
    sa_result_url: str | None
    sa_temp_services: list[dict]


# ---------------------------------------------------------------------------
# Helper functions (moved from orchestrator.py)
# ---------------------------------------------------------------------------

def _inject_session_context(memory: SharedMemory, context: dict[str, Any]) -> None:
    """Inject session context from SessionFacade into SharedMemory."""
    if context.get("selected_layer"):
        layer = context["selected_layer"]
        memory.selected_layer_id = layer.get("layer_id")
        if layer.get("layer_id"):
            memory.update_layer(
                layer["layer_id"],
                layer_type=layer.get("layer_type", layer.get("layer_title", "")),
                service_url=layer.get("service_url", ""),
                definition_expression=layer.get("definition_expression", "1=1"),
                feature_count=layer.get("feature_count", 0),
            )

    if context.get("available_services"):
        memory.user_preferences["available_services"] = context["available_services"]

    if context.get("map_context"):
        memory.user_preferences["map_context"] = context["map_context"]

    if context.get("conversation_history"):
        memory.user_preferences["conversation_history"] = context["conversation_history"]

    if context.get("last_query_result") and not memory.last_query_result:
        lqr = context["last_query_result"]
        memory.last_query_result = QueryResult(
            layer_type=lqr.get("layer_type", ""),
            feature_count=lqr.get("feature_count", 0),
            definition_expression=lqr.get("definition_expression", "1=1"),
            service_url="",
        )


def _resolve_layer_type(
    parameters: dict[str, Any], memory: SharedMemory
) -> dict[str, Any]:
    """Resolve generic layer_type phrases from last query context."""
    layer_type = parameters.get("layer_type", "")
    if not layer_type:
        return parameters

    generic_phrases = (
        "usar capa", "capa seleccionada", "capa actual",
        "misma capa", "datos actuales",
    )
    is_generic = any(phrase in layer_type.lower() for phrase in generic_phrases)

    if is_generic and memory.last_query_result:
        real_layer = memory.last_query_result.layer_type
        logger.info(
            f"[Graph] Resolved generic layer_type '{layer_type}' "
            f"-> '{real_layer}' from last query"
        )
        parameters = {**parameters, "layer_type": real_layer}

    return parameters


def _prepare_pipeline_data(intent: str, memory: SharedMemory) -> dict[str, Any]:
    """Prepare initial pipeline data, including re-visualize reconstruction.

    Uses fields stored directly in QueryResult (cache-independent).
    Falls back to metadata cache only for fields missing in QueryResult
    (backwards compat with older sessions).
    """
    pipeline_data: dict[str, Any] = {}

    if intent == "visualize" and memory.last_query_result:
        logger.info("[Graph] Re-visualize only - reusing last query data")
        qr = memory.last_query_result

        # Primary source: stored in QueryResult (survives cache expiry)
        geometry_type = qr.geometry_type or ""
        display_field = qr.display_field or ""
        field_aliases = qr.field_aliases or {}
        categorical_values = qr.categorical_field_values or {}
        numeric_fields = qr.numeric_fields or []
        string_fields = qr.string_fields or []
        date_fields = qr.date_fields or []

        # Fallback: metadata cache (for sessions saved before this change)
        if not geometry_type:
            cached_meta = memory.get_cached_metadata(qr.service_url)
            if cached_meta:
                geometry_type = cached_meta.get("geometryType", "")
                display_field = display_field or cached_meta.get("displayField", "")
                if not field_aliases:
                    field_aliases = {
                        f.get("name", ""): f.get("alias", f.get("name", ""))
                        for f in cached_meta.get("fields", [])
                    }

        rebuilt: dict[str, Any] = {
            "count": qr.feature_count,
            "filtered_count": qr.feature_count,
            "service_url": qr.service_url,
            "definition_expression": qr.definition_expression,
            "layer_type": qr.layer_type,
            "visualization_field": qr.visualization_field,
            "visualization_hint": qr.visualization_hint,
            "field_statistics": qr.field_statistics or {},
            "extent": qr.extent,
            "features": [],
            "categorical_field_values": categorical_values,
            "field_aliases": field_aliases,
            "display_field": display_field,
            "metadata": {
                "geometry_type": geometry_type,
                "numeric_fields": numeric_fields,
                "string_fields": string_fields,
                "date_fields": date_fields,
            },
        }
        pipeline_data["geo_data"] = rebuilt

    return pipeline_data


def _update_memory(
    memory: SharedMemory,
    state: "PipelineState",
) -> None:
    """Update memory after pipeline execution."""
    geo_data = state.get("geo_data")
    parameters = state.get("parameters", {})

    if geo_data and geo_data.get("count", 0) > 0:
        meta = geo_data.get("metadata", {})
        memory.last_query_result = QueryResult(
            layer_type=geo_data.get("layer_type", ""),
            feature_count=geo_data.get("count", 0),
            definition_expression=geo_data.get("definition_expression", "1=1"),
            service_url=geo_data.get("service_url", ""),
            field_statistics=geo_data.get("field_statistics"),
            extent=geo_data.get("extent"),
            visualization_hint=parameters.get("visualization_hint"),
            visualization_field=geo_data.get("visualization_field"),
            geometry_type=meta.get("geometry_type", ""),
            display_field=geo_data.get("display_field", ""),
            field_aliases=geo_data.get("field_aliases"),
            categorical_field_values=geo_data.get("categorical_field_values"),
            numeric_fields=meta.get("numeric_fields"),
            string_fields=meta.get("string_fields"),
            date_fields=meta.get("date_fields"),
        )

    viz_config = state.get("visualization_config")
    if memory.last_query_result and viz_config:
        fl = viz_config.get("feature_layer", {})
        renderer = fl.get("renderer", {})
        memory.last_query_result.renderer_type = renderer.get("type")


def _generate_narration(state: "PipelineState") -> str:
    """Generate a fallback narration based on state.

    This is a last-resort fallback.  Normally the Visualizer provides
    a proactive, LLM-generated narration.
    """
    geo_data = state.get("geo_data")
    if not geo_data:
        return "Solicitud procesada."

    count = geo_data.get("count", 0)
    layer_type = geo_data.get("layer_type", "datos")

    if count == 0:
        return f"No se encontraron {layer_type} con los criterios especificados."

    return "Datos cargados en el mapa."


# ---------------------------------------------------------------------------
# Transit layer: spotlight detection
# ---------------------------------------------------------------------------

def _apply_spotlight(viz_config: dict[str, Any], geo_data: dict[str, Any] | None) -> None:
    """Detect single-feature results and apply spotlight presentation.

    This is a graph transit layer concern — routing/presentation behavior,
    not a visualization decision. Modifies viz_config in place.
    """
    if not geo_data:
        return

    features = geo_data.get("features", [])
    if len(features) != 1:
        return

    from .agents.camera_builder import build_spotlight

    feature = features[0]
    camera_action = viz_config.get("camera_action")
    spotlight_data = build_spotlight(feature, geo_data, camera_action)

    if not spotlight_data:
        return

    viz_config["is_spotlight"] = True
    viz_config["spotlight_data"] = spotlight_data

    # Override camera for spotlight presentation
    feature_layer = viz_config.get("feature_layer")
    if feature_layer:
        feature_layer["zoom_to_extent"] = False

    coords = spotlight_data.get("coordinates", {})
    if coords.get("longitude") and coords.get("latitude"):
        camera_config = viz_config.get("camera_config", {})
        viz_config["camera_action"] = {
            "type": "goto",
            "target": {
                "center": [coords["longitude"], coords["latitude"]],
                "zoom": camera_config.get("zoom", 18),
                "tilt": camera_config.get("tilt", 65),
                "heading": camera_config.get("heading", 0),
            },
            "duration": camera_config.get("duration", 2500),
        }


# ---------------------------------------------------------------------------
# Retry helpers
# ---------------------------------------------------------------------------

async def _replan_and_retry(
    planner: Any,
    agent: Any,
    context: AgentContext,
    failed_result: AgentResult,
    writer: Any,
) -> AgentResult:
    """Replan and retry after an agent error."""
    logger.warning(f"[Graph] {agent.name} failed, attempting replan...")
    writer({"type": "processing", "step": "Reintentando con parámetros alternativos...", "node": "planner"})

    replan_result = await planner.plan(
        f"La consulta anterior falló con error: {failed_result.error}. "
        f"Solicitud original: {context.user_message}. "
        f"Intenta con parámetros más simples o un filtro más amplio.",
        context.memory,
        context.session_context,
    )

    if not replan_result.get("needs_clarification") and replan_result.get("agents"):
        new_params = replan_result.get("parameters", {})
        context.plan_parameters = new_params
        retry_result = await agent.run(context)
        if retry_result.success:
            return retry_result

    return failed_result


async def _retry_zero_results(
    agent: Any,
    context: AgentContext,
    agent_result: AgentResult,
    writer: Any,
) -> AgentResult:
    """Retry without filter when a successful query returned 0 results."""
    geo_data = agent_result.data.get("geo_data", {})
    if not geo_data:
        return agent_result

    count = geo_data.get("count", 0)
    filtered_count = geo_data.get("filtered_count", 0)
    if count > 0 or filtered_count > 0:
        return agent_result

    applied_filter = geo_data.get("definition_expression", "1=1")
    if not applied_filter or applied_filter == "1=1":
        return agent_result

    logger.warning(
        f"[Graph] 0 results with filter '{applied_filter}' - retrying without filter"
    )
    writer({"type": "processing", "step": "Ampliando búsqueda...", "node": agent.name})

    original_params = context.plan_parameters
    context.plan_parameters = {**original_params, "filter_hint": None}
    retry_result = await agent.run(context)

    retry_geo = retry_result.data.get("geo_data", {})
    if retry_result.success and retry_geo and retry_geo.get("count", 0) > 0:
        return retry_result

    context.plan_parameters = original_params
    return agent_result


# ---------------------------------------------------------------------------
# Graph nodes
# ---------------------------------------------------------------------------

async def init_node(state: PipelineState) -> dict:
    """Prepare memory, inject session context. Load from Redis if available."""
    store = get_memory_store()
    memory = await store.load_from_redis(state["session_id"])
    memory.add_message("user", state["user_message"])
    if state.get("session_context"):
        _inject_session_context(memory, state["session_context"])
    memory.user_preferences["arcgis_token"] = state["arcgis_token"]
    return {"memory": memory}


async def _make_planner_node(planner: Any):
    """Factory that captures planner agent reference."""

    async def planner_node(state: PipelineState) -> dict:
        """Run PlannerAgent — uses OpenAI SDK internally via llm_structured()."""
        writer = get_stream_writer()
        writer({"type": "processing", "step": "Analizando tu solicitud...", "node": "planner"})

        memory: SharedMemory = state["memory"]
        plan = await planner.plan(state["user_message"], memory, state.get("session_context"))

        intent = plan.get("intent", "")
        agents = plan.get("agents", [])
        parameters = plan.get("parameters", {})

        # Guardrail: resolve generic layer_type
        parameters = _resolve_layer_type(parameters, memory)

        # Extract confidence from planner
        planner_confidence = plan.get("confidence")
        confidence_data: dict[str, Any] = {}
        if planner_confidence is not None:
            try:
                confidence_data["planner"] = float(planner_confidence)
            except (ValueError, TypeError):
                pass

        result: dict[str, Any] = {
            "plan": plan,
            "intent": intent,
            "agents_to_run": agents,
            "parameters": parameters,
            "clarification": plan.get("clarification") if plan.get("needs_clarification") else None,
            "confidence_data": confidence_data or None,
        }

        if intent in ("greeting", "help"):
            result["narration_text"] = plan.get("response", "")

        return result

    return planner_node


async def _make_executor_node(planner: Any, executor: Any, descriptor: Any):
    """Factory that captures executor + planner references for retry."""

    async def executor_node(state: PipelineState) -> dict:
        """Run ExecutorAgent — uses OpenAI SDK for WHERE/ORDER BY decisions."""
        writer = get_stream_writer()
        writer({"type": "processing", "step": f"Consultando datos...", "node": descriptor.name})

        memory: SharedMemory = state["memory"]
        ctx = AgentContext(
            user_message=state["user_message"],
            plan_parameters=state["parameters"],
            memory=memory,
            pipeline_data=state["pipeline_data"],
            arcgis_token=state["arcgis_token"],
            session_context=state.get("session_context"),
        )

        result = await executor.run(ctx)

        # Retry on error (replan)
        if not result.success and descriptor.retry_on_error:
            result = await _replan_and_retry(planner, executor, ctx, result, writer)

        if not result.success:
            return {
                "error": result.error,
                "narration_text": f"Error en la consulta: {result.error}",
            }

        # Retry zero results
        result = await _retry_zero_results(executor, ctx, result, writer)

        # Check skip_visualization
        if result.data.get("skip_visualization"):
            narration = result.narration or ""
            memory.add_message("assistant", narration, state.get("intent", ""))
            return {
                "narration_text": narration,
                "pipeline_data": {**state["pipeline_data"], **result.data},
            }

        # Merge into pipeline_data for downstream
        new_pipeline = {**state["pipeline_data"], **result.data}

        out: dict[str, Any] = {
            "pipeline_data": new_pipeline,
        }

        if "geo_data" in result.data:
            out["geo_data"] = result.data["geo_data"]
        if result.narration:
            out["narration_text"] = result.narration

        # Merge executor confidence
        executor_confidence = result.data.get("confidence")
        if executor_confidence is not None:
            existing = state.get("confidence_data") or {}
            try:
                existing["executor"] = float(executor_confidence)
            except (ValueError, TypeError):
                pass
            out["confidence_data"] = existing

        writer({"type": "data", "count": result.data.get("geo_data", {}).get("count", 0)})

        return out

    return executor_node


async def _make_visualizer_node(visualizer: Any, descriptor: Any):
    """Factory that captures visualizer reference."""

    async def visualizer_node(state: PipelineState) -> dict:
        """Run VisualizerAgent — uses OpenAI SDK for renderer/camera decisions.

        Transit layer responsibilities:
        - Detect spotlight (single-feature presentation) and modify viz_config
        - Build frontend actions from viz_config
        """
        writer = get_stream_writer()
        writer({"type": "processing", "step": "Preparando visualización...", "node": descriptor.name})

        ctx = AgentContext(
            user_message=state["user_message"],
            plan_parameters=state["parameters"],
            memory=state["memory"],
            pipeline_data=state["pipeline_data"],
            arcgis_token=state["arcgis_token"],
            session_context=state.get("session_context"),
        )

        result = await visualizer.run(ctx)

        out: dict[str, Any] = {}
        viz_config = result.data.get("visualization_config")

        if viz_config:
            # Transit layer: spotlight detection + action building
            _apply_spotlight(viz_config, state.get("geo_data"))
            from .agents.camera_builder import build_actions
            out["visualization_config"] = viz_config
            out["actions"] = build_actions(viz_config)

        if result.narration:
            out["narration_text"] = result.narration

        # Merge visualizer confidence
        viz_confidence = result.data.get("confidence")
        if viz_confidence is not None:
            existing = state.get("confidence_data") or {}
            try:
                existing["visualizer"] = float(viz_confidence)
            except (ValueError, TypeError):
                pass
            out["confidence_data"] = existing

        return out

    return visualizer_node


async def _make_visualizer_only_node(visualizer: Any, descriptor: Any):
    """Factory for re-visualize path (skip executor, reuse cached data)."""

    async def visualizer_only_node(state: PipelineState) -> dict:
        """Re-visualize using cached data from memory."""
        writer = get_stream_writer()
        writer({"type": "processing", "step": "Actualizando visualización...", "node": descriptor.name})

        memory: SharedMemory = state["memory"]

        # Reconstruct pipeline_data from memory for re-visualize
        pipeline_data = _prepare_pipeline_data("visualize", memory)

        geo_data = pipeline_data.get("geo_data")
        if not geo_data:
            logger.warning("[visualizer_only] No previous query data available for re-visualization")
            return {
                "actions": [],
                "narration": "No hay datos previos para visualizar. Primero realiza una consulta.",
                "errors": [],
            }

        # Override cached hints with current planner parameters —
        # the Planner's NEW visualization_hint must win over the
        # stale one stored in memory.last_query_result.
        params = state["parameters"]
        if params.get("visualization_hint"):
            geo_data["visualization_hint"] = params["visualization_hint"]
        if params.get("visualization_field"):
            geo_data["visualization_field"] = params["visualization_field"]

        ctx = AgentContext(
            user_message=state["user_message"],
            plan_parameters=params,
            memory=memory,
            pipeline_data=pipeline_data,
            arcgis_token=state["arcgis_token"],
            session_context=state.get("session_context"),
        )

        result = await visualizer.run(ctx)

        out: dict[str, Any] = {
            "pipeline_data": pipeline_data,
        }

        viz_config = result.data.get("visualization_config")
        if viz_config:
            # Transit layer: spotlight detection + action building
            _apply_spotlight(viz_config, geo_data)
            from .agents.camera_builder import build_actions
            out["visualization_config"] = viz_config
            out["actions"] = build_actions(viz_config)

        if result.narration:
            out["narration_text"] = result.narration

        return out

    return visualizer_only_node


async def finalize_node(state: PipelineState) -> dict:
    """Update memory with results, ensure narration exists. Flush to Redis."""
    memory: SharedMemory = state["memory"]
    _update_memory(memory, state)

    narration = state.get("narration_text") or _generate_narration(state)

    # Append confidence indicator when average is low
    confidence_data = state.get("confidence_data")
    if confidence_data:
        scores = [v for v in confidence_data.values() if isinstance(v, (int, float))]
        if scores:
            avg = sum(scores) / len(scores)
            if avg < 0.7:
                pct = round(avg * 100)
                narration = f"{narration} (Confianza: {pct}%)"

    intent = state.get("intent", "")
    memory.add_message("assistant", narration, intent)

    # Persist memory to Redis
    await get_memory_store().save(state["session_id"])

    return {"narration_text": narration}


# ---------------------------------------------------------------------------
# Spatial analysis subgraph (plan → validate → execute)
# ---------------------------------------------------------------------------

def _route_after_sa_validate(
    state: SpatialSubgraphState,
) -> Literal["execute", "replan", "error"]:
    """Route after geometry validation in the spatial subgraph."""
    if state.get("error"):
        return "error"
    if state.get("sa_validation_feedback"):
        if (state.get("sa_retry_count") or 0) >= 2:
            return "error"
        return "replan"
    return "execute"


async def build_spatial_subgraph(
    spatial_analyst: Any,
    descriptor: Any,
) -> CompiledStateGraph:
    """Build the spatial analysis subgraph with plan/validate/execute phases.

    Replaces both _make_spatial_analyst_node and _make_spatial_only_node
    with a single subgraph that includes geometry validation and retry.
    """

    async def sa_plan_node(state: SpatialSubgraphState) -> dict:
        """Phase 1: LLM decides tool chain."""
        writer = get_stream_writer()
        writer({"type": "processing", "step": "Planificando análisis espacial...", "node": "spatial_analyst"})

        memory: SharedMemory = state["memory"]
        plan_result = await spatial_analyst.plan_chain(
            user_message=state["user_message"],
            plan_params=state["parameters"],
            memory=memory,
            arcgis_token=state["arcgis_token"],
            session_context=state.get("session_context"),
            geo_data=state.get("geo_data") or {},
            validation_feedback=state.get("sa_validation_feedback"),
        )

        if plan_result.get("error"):
            return {
                "error": plan_result["error"],
                "narration_text": "No pude determinar qué análisis espacial realizar.",
                "sa_chain": [],
                "sa_decision": {},
                "sa_resolved_urls": plan_result.get("resolved_urls", {}),
                "sa_resolved_metadata": plan_result.get("resolved_metadata", {}),
            }

        decision = plan_result["decision"]
        confidence_data: dict[str, Any] = {}
        sa_confidence = decision.get("confidence")
        if sa_confidence is not None:
            existing = state.get("confidence_data") or {}
            try:
                existing["spatial_analyst"] = float(sa_confidence)
            except (ValueError, TypeError):
                pass
            confidence_data = existing

        return {
            "sa_chain": plan_result["chain"],
            "sa_decision": decision,
            "sa_resolved_urls": plan_result["resolved_urls"],
            "sa_resolved_metadata": plan_result["resolved_metadata"],
            "sa_validation_feedback": None,  # Clear previous feedback
            "confidence_data": confidence_data or None,
        }

    def sa_validate_node(state: SpatialSubgraphState) -> dict:
        """Phase 2: Validate geometric compatibility (sync, no LLM)."""
        chain = state.get("sa_chain") or []
        if not chain:
            return {}

        validation = spatial_analyst.validate_chain(
            chain=chain,
            resolved_metadata=state.get("sa_resolved_metadata") or {},
            geo_data=state.get("geo_data") or {},
        )

        if validation["valid"]:
            return {"sa_validation_feedback": None}

        if validation.get("error"):
            return {
                "error": validation["error"],
                "narration_text": f"Incompatibilidad geométrica: {validation['error']}",
            }

        return {"sa_validation_feedback": validation["feedback"]}

    async def sa_replan_node(state: SpatialSubgraphState) -> dict:
        """Increment retry count and prepare for re-planning."""
        writer = get_stream_writer()
        feedback = state.get("sa_validation_feedback", "")
        retry = (state.get("sa_retry_count") or 0) + 1
        writer({
            "type": "processing",
            "step": f"Re-planificando análisis (intento {retry})...",
            "node": "spatial_analyst",
        })
        logger.info(f"[SpatialSubgraph] Re-planning (attempt {retry}): {feedback}")
        return {
            "sa_retry_count": retry,
            "sa_chain": None,
            "sa_decision": None,
        }

    async def sa_execute_node(state: SpatialSubgraphState) -> dict:
        """Phase 3: Execute GP job chain."""
        writer = get_stream_writer()
        writer({"type": "processing", "step": "Ejecutando análisis espacial...", "node": "spatial_analyst"})

        memory: SharedMemory = state["memory"]
        chain = state.get("sa_chain") or []

        exec_result = await spatial_analyst.execute_chain(
            chain=chain,
            arcgis_token=state["arcgis_token"],
            session_context=state.get("session_context"),
            memory=memory,
            stream_writer=writer,
        )

        if exec_result.get("error"):
            return {
                "error": exec_result["error"],
                "narration_text": exec_result.get("narration", "Error en el análisis espacial."),
            }

        decision = state.get("sa_decision") or {}
        # Use partial narration if chain didn't fully complete,
        # otherwise use the LLM's narration hint.
        narration = exec_result.get("narration") or decision.get("narration_hint", "Análisis espacial completado.")
        return {
            "sa_result_url": exec_result["result_url"],
            "sa_temp_services": exec_result.get("temp_services", []),
            "narration_text": narration,
        }

    async def sa_enrich_node(state: SpatialSubgraphState) -> dict:
        """Transit layer: enrich result service for the Visualizer."""
        writer = get_stream_writer()
        result_url = state.get("sa_result_url")
        if not result_url:
            return {}

        writer({"type": "processing", "step": "Preparando datos del resultado...", "node": "spatial_analyst"})

        from .agents.executor_stats import enrich_result_service
        memory: SharedMemory = state["memory"]
        params = state.get("parameters") or {}

        enriched = await enrich_result_service(
            service_url=result_url,
            token=state["arcgis_token"],
            memory=memory,
            layer_type=params.get("layer_type", ""),
            visualization_hint=params.get("visualization_hint"),
        )
        enriched["is_analysis_result"] = True

        # Merge into pipeline_data
        new_pipeline = dict(state.get("pipeline_data") or {})
        decision = state.get("sa_decision") or {}
        chain = state.get("sa_chain") or []
        new_pipeline["result_url"] = result_url
        new_pipeline["chain_tools"] = [s.get("tool", "") for s in chain]
        new_pipeline["confidence"] = decision.get("confidence")
        new_pipeline["geo_data"] = enriched

        return {
            "geo_data": enriched,
            "pipeline_data": new_pipeline,
        }

    async def sa_error_node(state: SpatialSubgraphState) -> dict:
        """Handle fatal errors or max retries exceeded."""
        if state.get("error"):
            return {}
        feedback = state.get("sa_validation_feedback", "")
        return {
            "error": f"Incompatibilidad geométrica no resuelta: {feedback}",
            "narration_text": f"No pude completar el análisis: {feedback}",
        }

    # Build the subgraph
    builder = StateGraph(SpatialSubgraphState)
    builder.add_node("sa_plan", sa_plan_node)
    builder.add_node("sa_validate", sa_validate_node)
    builder.add_node("sa_replan", sa_replan_node)
    builder.add_node("sa_execute", sa_execute_node)
    builder.add_node("sa_enrich", sa_enrich_node)
    builder.add_node("sa_error", sa_error_node)

    builder.add_edge(START, "sa_plan")
    builder.add_edge("sa_plan", "sa_validate")
    builder.add_conditional_edges("sa_validate", _route_after_sa_validate, {
        "execute": "sa_execute",
        "replan": "sa_replan",
        "error": "sa_error",
    })
    builder.add_edge("sa_replan", "sa_plan")  # Loop back
    builder.add_edge("sa_execute", "sa_enrich")
    builder.add_edge("sa_enrich", END)
    builder.add_edge("sa_error", END)

    return builder.compile()


# ---------------------------------------------------------------------------
# Routing functions (conditional edges)
# ---------------------------------------------------------------------------

_SPATIAL_INTENTS = frozenset({
    "spatial_query", "spatial_analysis", "hotspot_analysis",
    "proximity", "accessibility",
})


def route_after_planner(
    state: PipelineState,
) -> Literal["executor", "visualizer_only", "spatial", "done"]:
    """Route based on intent."""
    if state.get("clarification"):
        return "done"
    intent = state.get("intent", "")
    if intent in ("greeting", "help"):
        return "done"
    if intent == "visualize":
        return "visualizer_only"
    # Spatial-only intents (no executor needed, spatial analyst uses service directly)
    if intent in ("spatial_analysis", "accessibility"):
        agents = state.get("agents_to_run", [])
        if "executor" not in agents:
            return "spatial"
    return "executor"


def route_after_executor(
    state: PipelineState,
) -> Literal["visualizer", "spatial", "finalize"]:
    """After executor: continue to visualizer, spatial analyst, or finalize."""
    if state.get("error"):
        return "finalize"
    # Skip visualization if executor flagged it or if query-only intent
    pipeline = state.get("pipeline_data", {})
    if pipeline.get("skip_visualization"):
        return "finalize"
    intent = state.get("intent", "")
    agents = state.get("agents_to_run", [])
    # Route to spatial analyst if intent requires it
    if intent in _SPATIAL_INTENTS or "spatial_analyst" in agents:
        return "spatial"
    if intent == "query" and "visualizer" not in agents:
        return "finalize"
    return "visualizer"


# ---------------------------------------------------------------------------
# Graph builder
# ---------------------------------------------------------------------------

async def build_agent_graph(
    planner: Any,
    executor: Any | None,
    executor_descriptor: Any | None,
    visualizer: Any | None,
    visualizer_descriptor: Any | None,
    registry: AgentRegistry,
    spatial_analyst: Any | None = None,
    spatial_analyst_descriptor: Any | None = None,
) -> CompiledStateGraph:
    """Build the LangGraph orchestration graph.

    Args:
        planner: PlannerAgent instance
        executor: ExecutorAgent instance (or None)
        executor_descriptor: AgentDescriptor for executor
        visualizer: VisualizerAgent instance (or None)
        visualizer_descriptor: AgentDescriptor for visualizer
        registry: AgentRegistry for future extensibility
        spatial_analyst: SpatialAnalystAgent instance (or None)
        spatial_analyst_descriptor: AgentDescriptor for spatial_analyst

    Returns:
        Compiled LangGraph StateGraph ready for ainvoke/astream
    """
    builder = StateGraph(PipelineState)

    # Create closured node functions
    planner_node = await _make_planner_node(planner)
    executor_node = await _make_executor_node(planner, executor, executor_descriptor)
    visualizer_node = await _make_visualizer_node(visualizer, visualizer_descriptor)
    visualizer_only_node = await _make_visualizer_only_node(visualizer, visualizer_descriptor)

    # Add nodes
    builder.add_node("init", init_node)
    builder.add_node("planner", planner_node)
    builder.add_node("executor", executor_node)
    builder.add_node("visualizer", visualizer_node)
    builder.add_node("visualizer_only", visualizer_only_node)
    builder.add_node("finalize", finalize_node)

    # Add spatial analyst subgraph if available (replaces 2 old node factories)
    has_spatial = spatial_analyst is not None and spatial_analyst_descriptor is not None
    if has_spatial:
        sa_subgraph = await build_spatial_subgraph(spatial_analyst, spatial_analyst_descriptor)
        builder.add_node("spatial", sa_subgraph)

    # Edges: START -> init -> planner
    builder.add_edge(START, "init")
    builder.add_edge("init", "planner")

    # Conditional: planner -> executor | visualizer_only | spatial | done
    # - "done" routes to finalize (not END) so memory is always persisted to Redis.
    # - When spatial agent isn't registered, spatial routes gracefully fallback
    #   to executor (query + visualize) instead of raising KeyError.
    planner_routes = {
        "executor": "executor",
        "visualizer_only": "visualizer_only",
        "spatial": "spatial" if has_spatial else "executor",
        "done": "finalize",
    }
    builder.add_conditional_edges("planner", route_after_planner, planner_routes)

    # Conditional: executor -> visualizer | spatial | finalize
    executor_routes = {
        "visualizer": "visualizer",
        "spatial": "spatial" if has_spatial else "visualizer",
        "finalize": "finalize",
    }
    builder.add_conditional_edges("executor", route_after_executor, executor_routes)

    # Linear edges
    builder.add_edge("visualizer", "finalize")
    builder.add_edge("visualizer_only", "finalize")

    if has_spatial:
        builder.add_edge("spatial", "visualizer")

    # Linear: finalize -> END
    builder.add_edge("finalize", END)

    return builder.compile()
