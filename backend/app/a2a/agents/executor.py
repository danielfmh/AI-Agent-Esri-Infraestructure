"""Executor Agent - Executes ArcGIS queries using LLM-driven decisions.

Orchestrates the query pipeline: metadata → LLM decision → query → stats → transform.
Query/retry logic lives in executor_query.py, stats/transform in executor_stats.py.
"""

import json
import logging
from pathlib import Path
from typing import Any

from app.services.arcgis.client import ArcGISClient
from app.services.arcgis.service_registry import DynamicServiceRegistry
from app.services.llm.base import LLMProvider
from app.services.session_facade import get_session_facade

from ..base_agent import BaseA2AAgent
from ..registry import AgentContext, AgentResult
from ..memory import SharedMemory

from .executor_query import (
    get_llm_query_decision,
    validate_order_by,
    execute_spatial_query,
    execute_regular_query,
    extract_filter_field,
)
from .executor_stats import (
    get_metadata_cached,
    get_categorical_values,
    get_count_and_stats,
    get_group_by_stats,
    transform_response,
)

logger = logging.getLogger(__name__)

# Load system prompt
PROMPT_PATH = Path(__file__).parent.parent / "prompts" / "consultor.txt"
SYSTEM_PROMPT = PROMPT_PATH.read_text(encoding="utf-8") if PROMPT_PATH.exists() else ""


class ExecutorAgent(BaseA2AAgent):
    """Agent that executes ArcGIS queries.

    This agent:
    1. Gets service metadata
    2. Uses LLM to decide query parameters
    3. Executes queries with retry logic
    4. Transforms results into DataSummaryForLLM
    """

    def __init__(self, llm: LLMProvider):
        super().__init__("executor", llm)
        self._client: ArcGISClient | None = None

    async def run(self, ctx: AgentContext) -> AgentResult:
        """Unified entry point - thin adapter over execute()."""
        result = await self.execute(
            user_message=ctx.user_message,
            plan_parameters=ctx.plan_parameters,
            memory=ctx.memory,
            arcgis_token=ctx.arcgis_token,
            session_context=ctx.session_context,
        )
        if result.get("error"):
            return AgentResult(success=False, data=result, error=result["error"])
        return AgentResult(success=True, data=result, narration=result.get("narration"))

    def _get_client(self, token: str) -> ArcGISClient:
        """Get or create ArcGIS client."""
        if self._client is None or self._client.token != token:
            self._client = ArcGISClient(token=token)
        return self._client

    async def execute(
        self,
        user_message: str,
        plan_parameters: dict[str, Any],
        memory: SharedMemory,
        arcgis_token: str = "",
        session_context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Execute a query based on plan parameters."""
        session_id = memory.session_id
        facade = get_session_facade()

        # Get valid token
        token = await facade.get_valid_token(session_id) or arcgis_token
        logger.info(f"[Executor] Token present: {bool(token)}, length: {len(token) if token else 0}")
        client = self._get_client(token)

        # Get dynamic service registry
        dynamic_registry = await facade.get_dynamic_registry(session_id)

        # Get layer type from parameters
        layer_type = plan_parameters.get("layer_type", "")
        location = plan_parameters.get("location")

        logger.info(f"[Executor] Query for layer_type: {layer_type}")

        # Find service config
        service_config = dynamic_registry.get_service_config(layer_type)

        if not service_config:
            return self._handle_no_service(layer_type, dynamic_registry)

        try:
            result = await self._execute_query(
                client=client,
                service_config=service_config,
                user_message=user_message,
                plan_parameters=plan_parameters,
                memory=memory,
                session_context=session_context,
            )

            # QueryResult is persisted by the graph's finalize node
            # (_update_memory) which has the complete view including
            # Planner hints. Agent does NOT duplicate this storage.
            return result

        except Exception as e:
            logger.exception(f"[Executor] Error: {e}")
            return {
                "error": str(e),
                "narration": f"Error al ejecutar la consulta: {str(e)}",
            }

    def _handle_no_service(
        self,
        layer_type: str,
        dynamic_registry: DynamicServiceRegistry,
    ) -> dict[str, Any]:
        """Handle case when no service is found."""
        if dynamic_registry.is_empty():
            return {
                "geo_data": {"features": [], "count": 0, "layer_type": layer_type},
                "narration": "No hay servicios disponibles. Selecciona un mapa del portal primero.",
                "skip_visualization": True,
            }

        available = [c.name for c in dynamic_registry.services.values() if hasattr(c, 'name')]
        return {
            "geo_data": {"features": [], "count": 0, "layer_type": layer_type},
            "narration": f"No encontré '{layer_type}'. Servicios disponibles: {', '.join(available)}.",
            "skip_visualization": True,
        }

    async def _execute_query(
        self,
        client: ArcGISClient,
        service_config: Any,
        user_message: str,
        plan_parameters: dict[str, Any],
        memory: SharedMemory,
        session_context: dict[str, Any] | None,
    ) -> dict[str, Any]:
        """Execute the actual query against ArcGIS."""
        service_url = service_config.url
        location = plan_parameters.get("location")

        # === STEP 1: Get metadata ===
        logger.info("[Executor] Step 1: Fetching metadata...")
        metadata = await get_metadata_cached(client, service_url, memory)
        fields_info = client.format_fields_for_llm(metadata) if metadata else ""
        field_names = [f.get("name") for f in metadata.get("fields", [])] if metadata else []

        # === STEP 2: Get categorical values ===
        logger.info("[Executor] Step 2: Fetching categorical values...")
        categorical_values = await get_categorical_values(client, service_url, metadata)

        if categorical_values:
            fields_info += "\n\n## Valores únicos por campo categórico:\n"
            for field_name, values in categorical_values.items():
                values_str = ", ".join([f"'{v}'" for v in values[:10]])
                if len(values) > 10:
                    values_str += f" ... (+{len(values) - 10} más)"
                fields_info += f"- {field_name}: [{values_str}]\n"

        # === STEP 3: LLM query decision ===
        logger.info("[Executor] Step 3: LLM query decision...")
        is_refinement = plan_parameters.get("refine_existing", False)
        current_def_expr = "1=1"
        if is_refinement:
            selected_layer = memory.get_selected_layer()
            if selected_layer:
                current_def_expr = selected_layer.definition_expression
        system_prompt = self._build_system_prompt(current_def_expr, session_context)

        query_decision = await get_llm_query_decision(
            llm_structured=self.llm_structured,
            user_message=user_message,
            plan_parameters=plan_parameters,
            metadata=metadata,
            fields_info=fields_info,
            memory=memory,
            session_context=session_context,
            system_prompt=system_prompt,
        )

        where_clause = query_decision.get("where_clause", "1=1")
        order_by_fields = query_decision.get("order_by_fields")
        raw_count = query_decision.get("result_record_count", 50)
        try:
            result_record_count = int(raw_count) if raw_count is not None else 50
        except (ValueError, TypeError):
            logger.warning(f"[Executor] Invalid result_record_count: {raw_count!r}, defaulting to 50")
            result_record_count = 50
        raw_buffer = query_decision.get("buffer_meters")
        try:
            buffer_meters = int(raw_buffer) if raw_buffer is not None else None
        except (ValueError, TypeError):
            logger.warning(f"[Executor] Invalid buffer_meters: {raw_buffer!r}, defaulting to None")
            buffer_meters = None
        visualization_field = query_decision.get("visualization_field")
        group_by_field = query_decision.get("group_by_field")

        # GUARDRAIL: If Planner sent no filter_hint (null/empty), enforce 1=1
        filter_hint = plan_parameters.get("filter_hint")
        if not filter_hint and where_clause != "1=1":
            logger.warning(
                f"[Executor] GUARDRAIL: filter_hint is empty but LLM produced "
                f"WHERE={where_clause}. Overriding to 1=1."
            )
            where_clause = "1=1"

        # Validate order_by_fields
        order_by_fields = validate_order_by(order_by_fields, field_names)

        logger.info(f"[Executor] WHERE: {where_clause} | ORDER BY: {order_by_fields} | LIMIT: {result_record_count}")

        # Record decision
        self.record_decision(
            memory=memory,
            decision_type="query",
            input_context=user_message,
            output=query_decision,
            reasoning=query_decision.get("reasoning", ""),
        )

        # === STEP 4: Execute query ===
        logger.info(f"[Executor] Step 4: Executing query WHERE={where_clause}")

        try:
            if location:
                result = await execute_spatial_query(
                    client, service_url, location, where_clause,
                    result_record_count, order_by_fields, buffer_meters,
                    field_names=field_names,
                )
            else:
                result = await execute_regular_query(
                    client, service_url, where_clause,
                    result_record_count, order_by_fields,
                    fields_info, user_message, self.llm_structured,
                    field_names=field_names,
                )

            # === STEP 5: Get count and statistics in parallel ===
            logger.info("[Executor] Step 5: Getting count and statistics...")
            filtered_count, field_statistics = await get_count_and_stats(
                client, service_url, where_clause, metadata
            )

            # === COUNT DIAGNOSTICS ===
            features_returned = len(result.get("features", []))
            max_record_count = metadata.get("maxRecordCount", "unknown") if metadata else "unknown"
            logger.info("=" * 60)
            logger.info("COUNT DIAGNOSTICS")
            logger.info(f"  Service URL: {service_url}")
            logger.info(f"  WHERE: {where_clause}")
            logger.info(f"  Features returned by query: {features_returned}")
            logger.info(f"  Count from returnCountOnly: {filtered_count}")
            logger.info(f"  result_record_count (LLM limit): {result_record_count}")
            logger.info(f"  Service maxRecordCount: {max_record_count}")
            if isinstance(max_record_count, int) and filtered_count == max_record_count:
                logger.warning(
                    f"  ⚠️ filtered_count ({filtered_count}) == maxRecordCount ({max_record_count}). "
                    f"Count may be capped by the server!"
                )
            if filtered_count == result_record_count and features_returned == result_record_count:
                logger.warning(
                    f"  ⚠️ All counts are {filtered_count}. Verify this is the real "
                    f"feature count and not a coincidental match with the LLM limit."
                )
            logger.info("=" * 60)

            # === STEP 5b: GROUP BY stats if analyze intent ===
            group_by_stats_result = None
            if group_by_field:
                logger.info(f"[Executor] Step 5b: GROUP BY {group_by_field}...")
                group_by_stats_result = await get_group_by_stats(
                    client, service_url, where_clause, group_by_field
                )

            # === STEP 6: Transform response ===
            logger.info("[Executor] Step 6: Transforming response...")
            filter_field = extract_filter_field(where_clause)
            transformed = transform_response(
                result=result,
                service_config=service_config,
                metadata=metadata,
                service_url=service_url,
                where_clause=where_clause,
                filtered_count=filtered_count,
                field_statistics=field_statistics,
                categorical_values=categorical_values,
                result_record_count=result_record_count,
                order_by_fields=order_by_fields,
                filter_field=filter_field,
                visualization_field=visualization_field,
                visualization_hint=plan_parameters.get("visualization_hint"),
                group_by_stats=group_by_stats_result,
            )

            narration = self._generate_narration(transformed)
            result_out: dict[str, Any] = {"geo_data": transformed, "narration": narration}
            if query_decision.get("confidence") is not None:
                result_out["confidence"] = query_decision["confidence"]
            return result_out

        except ValueError as e:
            logger.error(f"[Executor] Query error: {e}")
            return {"error": str(e), "narration": f"Error en la consulta: {str(e)}"}

    def _build_system_prompt(
        self,
        current_filter: str,
        session_context: dict[str, Any] | None,
    ) -> str:
        """Build system prompt with context."""
        prompt = SYSTEM_PROMPT or "Eres un experto en consultas ArcGIS REST API."

        selected_layer_info = "No hay capa seleccionada actualmente."
        if session_context and session_context.get("selected_layer_info"):
            selected_layer_info = session_context["selected_layer_info"]

        prompt = prompt.replace("{selected_layer_info}", selected_layer_info)
        prompt = prompt.replace("{current_definition_expression}", current_filter)

        extra_context = ""
        if session_context:
            conv_history = session_context.get("conversation_history", "")
            if conv_history and conv_history != "Sin conversación previa.":
                extra_context += f"\n\n## Historial de Conversación\n{conv_history}"
            map_ctx = session_context.get("map_context", "")
            if map_ctx:
                extra_context += f"\n\n## Estado del Mapa\n{map_ctx}"

        if extra_context:
            prompt += extra_context

        return prompt

    def _generate_narration(self, result: dict[str, Any]) -> str:
        """Generate a brief narration for query results.

        This is an interim narration — the Visualizer will replace it
        with a richer, LLM-generated insight.  Keep it minimal.
        """
        count = result.get("count", 0)
        layer_type = result.get("service", result.get("layer_type", "datos"))

        if count == 0:
            return f"No encontré resultados de {layer_type}."

        # Minimal — the Visualizer will overwrite with proactive insight
        return f"Consultando {layer_type}..."
