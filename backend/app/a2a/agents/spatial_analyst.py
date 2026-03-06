"""SpatialAnalyst Agent - LLM-driven spatial analysis using ArcGIS GP Services.

Decides which spatial analysis tool(s) to use and with what parameters,
then executes the job(s) via GPJobEngine.

Responsibilities (and ONLY these):
- Resolve service URLs + fetch metadata for the LLM prompt
- Ask the LLM which tool chain to execute
- Run the GP job chain via GPJobEngine
- Return the result URL + metadata for the graph to enrich

Does NOT:
- Build geo_data for the Visualizer (graph transit layer does this)
- Fetch stats/categorical values from the result (enrich_result_service does this)
- Decide how to visualize (Visualizer agent does this)

Supported operations:
- Buffer / Drive Time Areas (proximity)
- Overlay (intersect, union, erase)
- Find Nearest / Summarize Nearby / Summarize Within
- Hot Spots / Point Clusters / Density
- Aggregate Points / Join Features / Dissolve
- Enrich Layer
"""

import logging
from typing import Any

from app.services.llm.base import LLMProvider
from app.services.arcgis.client import ArcGISClient
from app.services.arcgis.gp_engine import get_gp_engine, GPJobError
from app.services.session_facade import get_session_facade

from ..base_agent import BaseA2AAgent
from ..registry import AgentContext, AgentResult
from ..memory import SharedMemory
from .executor_stats import get_metadata_cached

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Geometry constraint constants (guardrail data)
# ---------------------------------------------------------------------------

_GEOM_POINT = "esriGeometryPoint"
_GEOM_LINE = "esriGeometryPolyline"
_GEOM_POLYGON = "esriGeometryPolygon"
_GEOM_ALL = frozenset({_GEOM_POINT, _GEOM_LINE, _GEOM_POLYGON})

# Per-tool, per-param: allowed geometry types
_TOOL_INPUT_CONSTRAINTS: dict[str, dict[str, frozenset[str]]] = {
    "CreateBuffers":        {"inputLayer": _GEOM_ALL},
    "CreateDriveTimeAreas": {"inputLayer": frozenset({_GEOM_POINT})},
    "FindNearest":          {"analysisLayer": _GEOM_ALL, "nearLayer": _GEOM_ALL},
    "SummarizeNearby":      {"sumNearbyLayer": _GEOM_ALL, "summaryLayer": _GEOM_ALL},
    "SummarizeWithin":      {"sumWithinLayer": frozenset({_GEOM_POLYGON}), "summaryLayer": _GEOM_ALL},
    "OverlayLayers":        {"inputLayer": _GEOM_ALL, "overlayLayer": _GEOM_ALL},
    "JoinFeatures":         {"targetLayer": _GEOM_ALL, "joinLayer": _GEOM_ALL},
    "DissolveBoundaries":   {"inputLayer": frozenset({_GEOM_POLYGON})},
    "FindHotSpots":         {"analysisLayer": frozenset({_GEOM_POINT, _GEOM_POLYGON})},
    "FindPointClusters":    {"analysisLayer": frozenset({_GEOM_POINT})},
    "CalculateDensity":     {"inputLayer": frozenset({_GEOM_POINT, _GEOM_LINE})},
    "AggregatePoints":      {"pointLayer": frozenset({_GEOM_POINT}), "polygonLayer": frozenset({_GEOM_POLYGON})},
    "EnrichLayer":          {"inputLayer": _GEOM_ALL},
}

# Output geometry produced by each tool (None = same as primary input)
_TOOL_OUTPUT_GEOMETRY: dict[str, str | None] = {
    "CreateBuffers": _GEOM_POLYGON,
    "CreateDriveTimeAreas": _GEOM_POLYGON,
    "OverlayLayers": _GEOM_POLYGON,
    "SummarizeWithin": _GEOM_POLYGON,
    "SummarizeNearby": _GEOM_POLYGON,
    "DissolveBoundaries": _GEOM_POLYGON,
    "FindHotSpots": _GEOM_POLYGON,
    "CalculateDensity": _GEOM_POLYGON,
    "AggregatePoints": _GEOM_POLYGON,
    "FindPointClusters": _GEOM_POINT,
    "JoinFeatures": None,
    "FindNearest": None,
    "EnrichLayer": None,
}

# Overlay(Intersect) pairs that always return 0 results
_OVERLAY_NEEDS_BUFFER = frozenset({
    (_GEOM_POINT, _GEOM_POINT),
    (_GEOM_POINT, _GEOM_LINE),
    (_GEOM_LINE, _GEOM_POINT),
})

# Normalize common LLM param value mistakes to valid ArcGIS API values.
# Keys: (param_name, wrong_value) → correct_value
_PARAM_VALUE_FIXES: dict[tuple[str, str], str] = {
    ("shapeType", "FishnetSquare"): "Fishnet",
    ("shapeType", "FishnetHexagon"): "Hexagon",
    ("shapeType", "fishnet"): "Fishnet",
    ("shapeType", "hexagon"): "Hexagon",
    ("shapeType", "Fishnet_Square"): "Fishnet",
    ("shapeType", "Fishnet_Hexagon"): "Hexagon",
}

# Correct ArcGIS output parameter name per tool (guardrail against LLM hallucination)
_TOOL_RESULT_PARAM: dict[str, str] = {
    "CreateBuffers": "bufferLayer",
    "CreateDriveTimeAreas": "driveTimeAreasLayer",
    "FindNearest": "nearestLayer",
    "SummarizeNearby": "resultLayer",
    "OverlayLayers": "outputLayer",
    "SummarizeWithin": "resultLayer",
    "JoinFeatures": "outputLayer",
    "DissolveBoundaries": "dissolvedLayer",
    "FindHotSpots": "hotSpotsResultLayer",
    "FindPointClusters": "pointClustersResultLayer",
    "CalculateDensity": "resultLayer",
    "AggregatePoints": "aggregatedLayer",
    "EnrichLayer": "enrichedLayer",
}


def _build_geometry_lookup(
    resolved_metadata: dict[str, dict[str, Any]],
    geo_data: dict[str, Any],
) -> dict[str, str]:
    """Build a URL → geometry_type lookup from metadata and geo_data."""
    lookup: dict[str, str] = {}

    for url, metadata in resolved_metadata.items():
        geom = metadata.get("geometryType")
        if geom:
            lookup[url] = geom

    if geo_data.get("service_url"):
        meta = geo_data.get("metadata", {})
        geom = meta.get("geometry_type", "")
        if geom:
            lookup[geo_data["service_url"]] = geom

    return lookup


def _resolve_layer_geometry(
    layer_ref: Any,
    geom_lookup: dict[str, str],
    previous_output_geom: str | None,
) -> str | None:
    """Resolve the geometry type for a layer reference.

    Handles:
    - dict with "url" key → lookup by URL
    - "$PREVIOUS_RESULT" string → use previous_output_geom
    - None → None
    """
    if layer_ref is None:
        return None

    if isinstance(layer_ref, str):
        if layer_ref == "$PREVIOUS_RESULT":
            return previous_output_geom
        return geom_lookup.get(layer_ref)

    if isinstance(layer_ref, dict):
        url = layer_ref.get("url", "")
        if url == "$PREVIOUS_RESULT":
            return previous_output_geom
        return geom_lookup.get(url)

    return None


class SpatialAnalystAgent(BaseA2AAgent):
    """Agent that performs spatial analysis using ArcGIS GP Services.

    The LLM decides which tool(s) to use and generates the full parameter
    configuration. The agent then submits and monitors GP jobs via GPJobEngine.
    """

    def __init__(self, llm: LLMProvider):
        super().__init__("spatial_analyst", llm)

    async def run(self, ctx: AgentContext) -> AgentResult:
        """Unified entry point for spatial analysis."""
        try:
            result = await self.analyze(ctx)
        except GPJobError as e:
            logger.error(f"[SpatialAnalyst] GP job error: {e}")
            return AgentResult(
                success=False,
                data={"error": str(e)},
                error=str(e),
                narration=f"Error en el análisis espacial: {e}",
            )
        except Exception as e:
            logger.exception(f"[SpatialAnalyst] Unexpected error: {e}")
            return AgentResult(
                success=False,
                data={"error": str(e)},
                error=str(e),
                narration="Ocurrió un error inesperado durante el análisis espacial.",
            )

        if result.get("error"):
            return AgentResult(
                success=False,
                data=result,
                error=result["error"],
                narration=result.get("narration", "Error en el análisis espacial."),
            )

        return AgentResult(
            success=True,
            data=result,
            narration=result.get("narration"),
        )

    # ------------------------------------------------------------------
    # Phase 1: Plan — resolve services, LLM decides tool chain, fix URLs
    # ------------------------------------------------------------------

    async def plan_chain(
        self,
        user_message: str,
        plan_params: dict[str, Any],
        memory: SharedMemory,
        arcgis_token: str,
        session_context: dict[str, Any] | None,
        geo_data: dict[str, Any],
        validation_feedback: str | None = None,
    ) -> dict[str, Any]:
        """Phase 1: Resolve services, LLM decides tool chain, fix URLs.

        Returns:
            chain: list[dict] — tool chain steps
            decision: dict — raw LLM decision
            resolved_urls: dict[str, str] — {layer_name: url}
            resolved_metadata: dict[str, dict] — {url: metadata_dict}
            error: str | None — error message if planning failed
        """
        resolved_urls, resolved_metadata = await self._resolve_services(
            memory, plan_params, arcgis_token,
        )

        system_prompt = self.load_prompt("spatial_analyst")
        system_prompt = self.format_prompt(
            system_prompt,
            geo_data_summary=self._build_geo_summary(geo_data),
            available_services=self._build_services_with_urls(resolved_urls),
            field_metadata=self._build_field_metadata(resolved_urls, resolved_metadata, geo_data),
            plan_parameters=self._format_plan_params(plan_params),
        )

        user_prompt = self._build_user_prompt(
            user_message, plan_params, geo_data, resolved_urls, resolved_metadata, memory,
        )

        if validation_feedback:
            user_prompt += (
                f"\n\n## CORRECCIÓN REQUERIDA (incompatibilidad geométrica)\n"
                f"{validation_feedback}\n"
                f"Modifica tu cadena de herramientas para resolver esta incompatibilidad.\n"
            )

        decision = await self.llm_structured(system_prompt, user_prompt)

        if not decision or not decision.get("chain"):
            return {
                "chain": [],
                "decision": decision or {},
                "resolved_urls": resolved_urls,
                "resolved_metadata": resolved_metadata,
                "error": "El LLM no pudo determinar qué análisis realizar.",
            }

        # Include previous analysis URL so _fix_urls_in_chain won't clobber it
        urls_for_fix = dict(resolved_urls)
        prev_url = self._get_previous_analysis_url(memory)
        if prev_url:
            urls_for_fix["_previous_analysis"] = prev_url

        chain = self._fix_urls_in_chain(decision["chain"], urls_for_fix, geo_data)

        self.record_decision(
            memory=memory,
            decision_type="spatial_analysis",
            input_context=user_message,
            output=decision,
            reasoning=decision.get("reasoning", ""),
        )

        return {
            "chain": chain,
            "decision": decision,
            "resolved_urls": resolved_urls,
            "resolved_metadata": resolved_metadata,
            "error": None,
        }

    # ------------------------------------------------------------------
    # Phase 2: Validate — programmatic geometry guardrail (no LLM)
    # ------------------------------------------------------------------

    def validate_chain(
        self,
        chain: list[dict[str, Any]],
        resolved_metadata: dict[str, dict[str, Any]],
        geo_data: dict[str, Any],
    ) -> dict[str, Any]:
        """Phase 2: Validate geometric compatibility of the tool chain.

        Returns:
            valid: bool
            error: str | None — fatal (unfixable)
            feedback: str | None — for re-planning (fixable via Buffer)
        """
        if not chain:
            return {"valid": True, "error": None, "feedback": None}

        geom_lookup = _build_geometry_lookup(resolved_metadata, geo_data)
        previous_output_geom: str | None = None

        for i, step in enumerate(chain):
            tool = step.get("tool", "")
            params = step.get("params", {})
            constraints = _TOOL_INPUT_CONSTRAINTS.get(tool)
            if not constraints:
                continue

            for param_key, allowed_geoms in constraints.items():
                layer_ref = params.get(param_key)
                geom = _resolve_layer_geometry(layer_ref, geom_lookup, previous_output_geom)
                if not geom:
                    continue

                if geom not in allowed_geoms:
                    # Check if this is fixable via buffer
                    allowed_names = ", ".join(
                        g.replace("esriGeometry", "") for g in sorted(allowed_geoms)
                    )
                    actual_name = geom.replace("esriGeometry", "")
                    msg = (
                        f"Paso {i+1} ({tool}): el parámetro '{param_key}' "
                        f"requiere geometría {allowed_names}, pero la capa tiene {actual_name}."
                    )

                    # Fatal: no way to auto-fix (e.g. FindPointClusters on polygons)
                    if allowed_geoms == frozenset({_GEOM_POINT}):
                        return {"valid": False, "error": msg, "feedback": None}
                    if allowed_geoms == frozenset({_GEOM_POLYGON}) and tool == "DissolveBoundaries":
                        return {"valid": False, "error": msg, "feedback": None}

                    # Fixable: suggest buffer
                    return {
                        "valid": False,
                        "error": None,
                        "feedback": (
                            f"{msg} Puedes agregar un paso CreateBuffers antes para "
                            f"convertir la capa a polígonos. TÚ decides la distancia del buffer."
                        ),
                    }

            # Check Overlay(Intersect) point+point / point+line
            if tool == "OverlayLayers":
                overlay_type = params.get("overlayType", "Intersect")
                if overlay_type == "Intersect":
                    input_geom = _resolve_layer_geometry(
                        params.get("inputLayer"), geom_lookup, previous_output_geom,
                    )
                    overlay_geom = _resolve_layer_geometry(
                        params.get("overlayLayer"), geom_lookup, previous_output_geom,
                    )
                    if input_geom and overlay_geom:
                        pair = (input_geom, overlay_geom)
                        if pair in _OVERLAY_NEEDS_BUFFER:
                            in_name = input_geom.replace("esriGeometry", "")
                            ov_name = overlay_geom.replace("esriGeometry", "")
                            return {
                                "valid": False,
                                "error": None,
                                "feedback": (
                                    f"Paso {i+1} (OverlayLayers Intersect): "
                                    f"{in_name}+{ov_name} siempre retorna 0 resultados. "
                                    f"Necesitas agregar un paso CreateBuffers antes de una de las capas "
                                    f"para convertirla a polígonos. TÚ decides la distancia del buffer."
                                ),
                            }

            # Track output geometry for $PREVIOUS_RESULT resolution
            output_geom = _TOOL_OUTPUT_GEOMETRY.get(tool)
            if output_geom:
                previous_output_geom = output_geom
            else:
                # Same as primary input
                first_param = next(iter(_TOOL_INPUT_CONSTRAINTS.get(tool, {})), None)
                if first_param:
                    previous_output_geom = _resolve_layer_geometry(
                        params.get(first_param), geom_lookup, previous_output_geom,
                    )

        return {"valid": True, "error": None, "feedback": None}

    # ------------------------------------------------------------------
    # Phase 3: Execute — GP jobs via GPJobEngine
    # ------------------------------------------------------------------

    async def execute_chain(
        self,
        chain: list[dict[str, Any]],
        arcgis_token: str,
        session_context: dict[str, Any] | None,
        memory: SharedMemory,
        stream_writer: Any = None,
    ) -> dict[str, Any]:
        """Phase 3: Execute GP job chain via GPJobEngine.

        Returns:
            result_url: str | None
            temp_services: list[dict]
            steps_completed: int
            narration: str
            error: str | None
        """
        portal_url = self._get_portal_url(session_context or {})
        if not portal_url:
            return {
                "result_url": None,
                "temp_services": [],
                "steps_completed": 0,
                "narration": "No se encontró la configuración del portal ArcGIS.",
                "error": "No se pudo determinar la URL del portal ArcGIS.",
            }

        engine = get_gp_engine()
        try:
            analysis_url = await engine.discover_analysis_url(portal_url, arcgis_token)
        except Exception as e:
            logger.error(f"[SpatialAnalyst] Failed to discover analysis URL: {e}")
            return {
                "result_url": None,
                "temp_services": [],
                "steps_completed": 0,
                "narration": None,
                "error": f"No se pudo conectar al servicio de análisis espacial: {e}",
            }

        steps = []
        for step in chain:
            tool = step["tool"]
            # Guardrail: override result_param with the correct ArcGIS output
            # parameter name. The LLM may hallucinate creative names like
            # "nearHospitalCalls" instead of "outputLayer".
            correct_param = _TOOL_RESULT_PARAM.get(tool)
            llm_param = step.get("result_param", "outputLayer")
            if correct_param and llm_param != correct_param:
                logger.warning(
                    f"[SpatialAnalyst] Fixed result_param for {tool}: "
                    f"'{llm_param}' → '{correct_param}'"
                )
            # Guardrail: normalize param values (e.g. shapeType "FishnetHexagon" → "Hexagon")
            params = dict(step.get("params", {}))
            for param_name, param_value in params.items():
                if isinstance(param_value, str):
                    fix_key = (param_name, param_value)
                    if fix_key in _PARAM_VALUE_FIXES:
                        corrected = _PARAM_VALUE_FIXES[fix_key]
                        logger.warning(
                            f"[SpatialAnalyst] Fixed param {param_name} for {tool}: "
                            f"'{param_value}' → '{corrected}'"
                        )
                        params[param_name] = corrected

            steps.append({
                "task": tool,
                "params": params,
                "result_param": correct_param or llm_param,
            })

        # Guardrail: resolve $PREVIOUS_RESULT in the first step from memory.
        # GPJobEngine only resolves it from prior steps in the SAME chain.
        # Cross-turn references (e.g. buffer from a previous conversation turn)
        # need to be resolved here.
        if steps:
            prev_url = self._get_previous_analysis_url(memory)
            if prev_url:
                first_params = steps[0]["params"]
                for key, value in first_params.items():
                    if value == "$PREVIOUS_RESULT":
                        logger.info(
                            f"[SpatialAnalyst] Resolved $PREVIOUS_RESULT in "
                            f"first step param '{key}' → {prev_url}"
                        )
                        first_params[key] = {"url": prev_url}
                    elif isinstance(value, dict) and value.get("url") == "$PREVIOUS_RESULT":
                        logger.info(
                            f"[SpatialAnalyst] Resolved $PREVIOUS_RESULT URL in "
                            f"first step param '{key}' → {prev_url}"
                        )
                        first_params[key] = {**value, "url": prev_url}

        chain_result = await engine.run_chain(
            analysis_url=analysis_url,
            steps=steps,
            token=arcgis_token,
            stream_writer=stream_writer,
        )

        result_url = chain_result.get("result_url")
        temp_services = chain_result.get("temp_services", [])

        if temp_services:
            existing = memory.user_preferences.get("analysis_temp_services", [])
            memory.user_preferences["analysis_temp_services"] = existing + temp_services

        # Store result URL for cross-turn references (survives executor overwrites)
        if result_url:
            memory.user_preferences["last_analysis_result_url"] = result_url

        # Handle partial chain results (some steps succeeded, last one failed)
        if chain_result.get("partial") and result_url:
            failed_step = chain_result.get("failed_step", "?")
            failed_error_raw = chain_result.get("failed_step_error", "Error desconocido")
            failed_error = self._humanize_gp_error(failed_error_raw)
            completed = chain_result.get("steps_completed", 0)
            total = len(steps)
            logger.warning(
                f"[SpatialAnalyst] Partial chain: {completed}/{total} steps "
                f"succeeded. Failed at {failed_step}: {failed_error_raw}"
            )
            return {
                "result_url": result_url,
                "temp_services": temp_services,
                "steps_completed": completed,
                "narration": (
                    f"Se completaron {completed} de {total} pasos del análisis. "
                    f"El paso '{failed_step}' no se pudo ejecutar: {failed_error}. "
                    f"Se muestran los resultados parciales obtenidos."
                ),
                "error": None,  # Not fatal — partial result is usable
            }

        # Total failure: no steps succeeded
        if chain_result.get("partial") and not result_url:
            failed_error_raw = chain_result.get("failed_step_error", "El análisis espacial falló.")
            return {
                "result_url": None,
                "temp_services": temp_services,
                "steps_completed": 0,
                "narration": None,
                "error": self._humanize_gp_error(failed_error_raw),
            }

        return {
            "result_url": result_url,
            "temp_services": temp_services,
            "steps_completed": chain_result.get("steps_completed", 0),
            "narration": "Análisis espacial completado.",
            "error": None,
        }

    # ------------------------------------------------------------------
    # analyze() — wrapper that calls all 3 phases sequentially
    # ------------------------------------------------------------------

    async def analyze(self, ctx: AgentContext) -> dict[str, Any]:
        """Core analysis logic: calls plan_chain → validate_chain → execute_chain.

        Kept as a convenience wrapper for direct usage and testing.
        The subgraph in graph.py calls the 3 phases individually.
        """
        memory: SharedMemory = ctx.memory
        plan_params = ctx.plan_parameters
        geo_data = ctx.pipeline_data.get("geo_data", {})
        arcgis_token = ctx.arcgis_token
        session_context = ctx.session_context or {}
        stream_writer = ctx.pipeline_data.get("_stream_writer")

        # Phase 1: Plan
        plan_result = await self.plan_chain(
            user_message=ctx.user_message,
            plan_params=plan_params,
            memory=memory,
            arcgis_token=arcgis_token,
            session_context=session_context,
            geo_data=geo_data,
        )

        if plan_result.get("error"):
            return {
                "error": plan_result["error"],
                "narration": "No pude determinar qué análisis espacial realizar. Intenta ser más específico.",
            }

        chain = plan_result["chain"]
        decision = plan_result["decision"]

        # Phase 2: Validate (with retry loop)
        max_retries = 2
        for attempt in range(max_retries + 1):
            validation = self.validate_chain(
                chain, plan_result["resolved_metadata"], geo_data,
            )

            if validation["valid"]:
                break

            if validation.get("error"):
                return {
                    "error": validation["error"],
                    "narration": f"Incompatibilidad geométrica: {validation['error']}",
                }

            if attempt >= max_retries:
                return {
                    "error": f"Incompatibilidad geométrica no resuelta: {validation['feedback']}",
                    "narration": f"No pude resolver la incompatibilidad: {validation['feedback']}",
                }

            # Re-plan with feedback
            plan_result = await self.plan_chain(
                user_message=ctx.user_message,
                plan_params=plan_params,
                memory=memory,
                arcgis_token=arcgis_token,
                session_context=session_context,
                geo_data=geo_data,
                validation_feedback=validation["feedback"],
            )

            if plan_result.get("error"):
                return {
                    "error": plan_result["error"],
                    "narration": "Error al re-planificar el análisis espacial.",
                }

            chain = plan_result["chain"]
            decision = plan_result["decision"]

        # Phase 3: Execute
        exec_result = await self.execute_chain(
            chain=chain,
            arcgis_token=arcgis_token,
            session_context=session_context,
            memory=memory,
            stream_writer=stream_writer,
        )

        if exec_result.get("error"):
            return {
                "error": exec_result["error"],
                "narration": exec_result.get("narration", "Error en el análisis espacial."),
            }

        return {
            "result_url": exec_result["result_url"],
            "narration": decision.get("narration_hint", "Análisis espacial completado."),
            "confidence": decision.get("confidence"),
            "confidence_factors": decision.get("confidence_factors", []),
            "suggested_next_steps": decision.get("suggested_next_steps", []),
            "chain_tools": [s.get("tool", "") for s in chain],
            "steps_completed": exec_result["steps_completed"],
        }

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    async def _resolve_services(
        self,
        memory: SharedMemory,
        plan_params: dict[str, Any],
        arcgis_token: str,
    ) -> tuple[dict[str, str], dict[str, dict[str, Any]]]:
        """Resolve layer names to real URLs AND fetch their metadata.

        Uses SharedMemory as cache (same pattern as Executor):
        - If Executor already ran → metadata is cached in memory, no extra HTTP call.
        - If spatial_only path → fetches metadata and caches for future use.

        Returns:
            (resolved_urls, resolved_metadata)
            - resolved_urls: {layer_name: url}
            - resolved_metadata: {url: metadata_dict}
        """
        facade = get_session_facade()
        registry = await facade.get_dynamic_registry(memory.session_id)
        client = ArcGISClient(token=arcgis_token)

        resolved_urls: dict[str, str] = {}
        resolved_metadata: dict[str, dict[str, Any]] = {}

        # Collect layer names to resolve
        layers_to_resolve: list[str] = []
        layer_type = plan_params.get("layer_type", "")
        if layer_type:
            layers_to_resolve.append(layer_type)
        secondary = plan_params.get("secondary_layer", "")
        if secondary:
            layers_to_resolve.append(secondary)

        for name in layers_to_resolve:
            config = registry.get_service_config(name)
            if not config:
                logger.warning(f"[SpatialAnalyst] Could not resolve layer '{name}'")
                continue

            resolved_urls[name] = config.url
            logger.info(f"[SpatialAnalyst] Resolved '{name}' → {config.url}")

            # Fetch metadata — hits SharedMemory cache if Executor already ran
            try:
                metadata = await get_metadata_cached(client, config.url, memory)
                resolved_metadata[config.url] = metadata
                logger.info(f"[SpatialAnalyst] Metadata for '{name}': {len(metadata.get('fields', []))} fields")
            except Exception as e:
                logger.warning(f"[SpatialAnalyst] Could not fetch metadata for '{name}': {e}")

        return resolved_urls, resolved_metadata

    def _build_field_metadata(
        self,
        resolved_urls: dict[str, str],
        resolved_metadata: dict[str, dict[str, Any]],
        geo_data: dict[str, Any],
    ) -> str:
        """Build formatted field metadata for the LLM prompt.

        Uses client.format_fields_for_llm() — the LLM MUST see real field
        names to build correct filters (e.g. nombre_del, not NAME).
        """
        client = ArcGISClient(token="")  # token not needed for formatting
        parts: list[str] = []

        for layer_name, url in resolved_urls.items():
            metadata = resolved_metadata.get(url)
            if not metadata:
                continue

            fields_text = client.format_fields_for_llm(metadata)
            geom_type = metadata.get("geometryType", "desconocido")

            parts.append(f"### {layer_name}")
            parts.append(f"- Geometría: {geom_type}")
            parts.append(fields_text)
            parts.append("")

        # Also include geo_data metadata if available (from executor)
        if geo_data.get("metadata") and geo_data.get("service_url"):
            geo_url = geo_data["service_url"]
            if geo_url not in resolved_metadata:
                meta = geo_data["metadata"]
                geom_type = meta.get("geometry_type", "")
                string_fields = meta.get("string_fields", [])
                numeric_fields = meta.get("numeric_fields", [])
                if string_fields or numeric_fields:
                    parts.append(f"### {geo_data.get('layer_type', 'Datos del Executor')}")
                    parts.append(f"- Geometría: {geom_type}")
                    if string_fields:
                        parts.append(f"- Campos texto: {', '.join(string_fields)}")
                    if numeric_fields:
                        parts.append(f"- Campos numéricos: {', '.join(numeric_fields)}")
                    parts.append("")

        if not parts:
            return "No hay metadatos de campos disponibles."

        return "\n".join(parts)

    def _build_services_with_urls(self, resolved: dict[str, str]) -> str:
        """Build a services section with real URLs for the LLM prompt."""
        if not resolved:
            return "No se pudieron resolver URLs de servicios."

        lines = ["**Servicios con URLs reales (USAR ESTAS EXACTAMENTE):**\n"]
        for name, url in resolved.items():
            lines.append(f"- **{name}**: `{url}`")
        lines.append(
            "\n**IMPORTANTE**: Usa EXACTAMENTE estas URLs en los parámetros inputLayer/analysisLayer. "
            "NO inventes ni modifiques URLs."
        )
        return "\n".join(lines)

    def _fix_urls_in_chain(
        self,
        chain: list[dict[str, Any]],
        resolved: dict[str, str],
        geo_data: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Post-process LLM chain to replace any hallucinated URLs with real ones.

        Guardrail: even if the LLM ignores the prompt and invents a URL,
        this replaces it with the correct one from the registry.
        """
        real_urls: dict[str, str] = dict(resolved)

        if geo_data.get("service_url"):
            layer_type = geo_data.get("layer_type", "")
            if layer_type:
                real_urls[layer_type] = geo_data["service_url"]

        if not real_urls:
            return chain

        fixed_chain = []
        for step in chain:
            step = dict(step)
            params = dict(step.get("params", {}))

            for key in ("inputLayer", "analysisLayer", "nearLayer",
                        "overlayLayer", "summaryLayer", "sumNearbyLayer",
                        "sumWithinLayer", "pointLayer", "polygonLayer",
                        "targetLayer", "joinLayer"):
                layer_ref = params.get(key)
                if not isinstance(layer_ref, dict) or not layer_ref.get("url"):
                    continue

                url = layer_ref["url"]
                is_real = any(url == real_url for real_url in real_urls.values())
                if is_real:
                    continue

                matched_url = self._match_url(url, real_urls)
                if matched_url:
                    logger.warning(
                        f"[SpatialAnalyst] Fixed hallucinated URL in {key}: "
                        f"{url} → {matched_url}"
                    )
                    layer_ref = dict(layer_ref)
                    layer_ref["url"] = matched_url
                    params[key] = layer_ref
                elif len(real_urls) == 1:
                    only_url = next(iter(real_urls.values()))
                    logger.warning(
                        f"[SpatialAnalyst] Replaced unknown URL in {key}: "
                        f"{url} → {only_url} (only service available)"
                    )
                    layer_ref = dict(layer_ref)
                    layer_ref["url"] = only_url
                    params[key] = layer_ref

            step["params"] = params
            fixed_chain.append(step)

        return fixed_chain

    @staticmethod
    def _match_url(hallucinated_url: str, real_urls: dict[str, str]) -> str | None:
        """Try to match a hallucinated URL to a real one by layer name."""
        hallucinated_lower = hallucinated_url.lower()
        for name, real_url in real_urls.items():
            if name.lower() in hallucinated_lower:
                return real_url
            real_parts = real_url.lower().split("/")
            for part in real_parts:
                if len(part) > 3 and part in hallucinated_lower:
                    return real_url
        return None

    def _build_geo_summary(self, geo_data: dict[str, Any]) -> str:
        """Build a text summary of available geo_data for the LLM."""
        if not geo_data:
            return "No hay datos geoespaciales disponibles del Executor."

        parts = []
        parts.append(f"Capa: {geo_data.get('layer_type', 'desconocido')}")
        parts.append(f"URL: {geo_data.get('service_url', '')}")
        parts.append(f"Features: {geo_data.get('count', 0)}")
        parts.append(f"Geometría: {geo_data.get('metadata', {}).get('geometry_type', '')}")
        parts.append(f"Filtro aplicado: {geo_data.get('definition_expression', '1=1')}")

        stats = geo_data.get("field_statistics", {})
        if stats:
            parts.append("\nEstadísticas de campos numéricos:")
            for field_name, field_stats in stats.items():
                if isinstance(field_stats, dict):
                    parts.append(
                        f"  {field_name}: min={field_stats.get('min')}, "
                        f"max={field_stats.get('max')}, avg={field_stats.get('avg')}"
                    )

        cat_vals = geo_data.get("categorical_field_values", {})
        if cat_vals:
            parts.append("\nCampos categóricos:")
            for field_name, values in cat_vals.items():
                vals_str = ", ".join(str(v) for v in values[:10])
                parts.append(f"  {field_name}: [{vals_str}]")

        return "\n".join(parts)

    def _format_plan_params(self, params: dict[str, Any]) -> str:
        """Format plan parameters for the prompt."""
        if not params:
            return "Sin parámetros específicos del plan."
        parts = [f"- {key}: {value}" for key, value in params.items() if value is not None]
        return "\n".join(parts) if parts else "Sin parámetros específicos."

    def _build_user_prompt(
        self,
        user_message: str,
        plan_params: dict[str, Any],
        geo_data: dict[str, Any],
        resolved_urls: dict[str, str] | None = None,
        resolved_metadata: dict[str, dict[str, Any]] | None = None,
        memory: SharedMemory | None = None,
    ) -> str:
        """Build the user prompt for the LLM."""
        parts = [f"## Solicitud del Usuario\n{user_message}"]

        if plan_params.get("spatial_hint"):
            parts.append(f"\n## Hint de Análisis Espacial\n{plan_params['spatial_hint']}")

        if plan_params.get("filter_hint"):
            parts.append(f"\n## Filtro Sugerido\n{plan_params['filter_hint']}")

        if geo_data.get("service_url"):
            parts.append(f"\n## URL del Servicio Principal (REAL - usar esta)\n{geo_data['service_url']}")
            where = geo_data.get("definition_expression", "1=1")
            if where and where != "1=1":
                parts.append(f"Filtro activo: {where}")

        if resolved_urls:
            parts.append("\n## URLs Reales de Servicios (OBLIGATORIO usar estas)")
            for name, url in resolved_urls.items():
                parts.append(f"- {name}: {url}")

        # Inject previous analysis result URL so LLM can reference it directly
        prev_analysis_url = self._get_previous_analysis_url(memory)
        if prev_analysis_url:
            parts.append(
                f"\n## RESULTADO DE ANÁLISIS ANTERIOR (usar esta URL directamente)\n"
                f"URL: `{prev_analysis_url}`\n"
                f"**IMPORTANTE**: Si necesitas usar el resultado del análisis anterior "
                f"(por ejemplo un buffer ya creado), usa esta URL directamente en el "
                f"parámetro correspondiente (overlayLayer, inputLayer, etc.). "
                f"NO uses $PREVIOUS_RESULT para referirte a resultados de turnos anteriores; "
                f"$PREVIOUS_RESULT solo sirve para encadenar pasos DENTRO de la misma cadena."
            )

        existing_filter = self._get_existing_filter(memory, resolved_urls)
        if existing_filter:
            parts.append(
                f"\n## FILTRO YA RESUELTO POR EL EXECUTOR (USAR EXACTAMENTE ESTE)\n"
                f"La consulta anterior ya encontró los datos con este filtro SQL:\n"
                f"`{existing_filter}`\n"
                f"**OBLIGATORIO**: Usa este filtro EXACTO en el parámetro 'filter' del inputLayer. "
                f"NO intentes construir otro filtro."
            )
        elif resolved_metadata and plan_params.get("filter_hint"):
            parts.append("\n## Campos de Texto para Filtro")
            for url, metadata in (resolved_metadata or {}).items():
                layer_name = next(
                    (n for n, u in (resolved_urls or {}).items() if u == url),
                    "servicio",
                )
                string_fields = [
                    f.get("name", "")
                    for f in metadata.get("fields", [])
                    if "String" in f.get("type", "")
                    and f.get("name", "").upper() not in ("OBJECTID", "GLOBALID", "SHAPE")
                ]
                if string_fields:
                    parts.append(f"- **{layer_name}** campos de texto: {', '.join(string_fields)}")

        return "\n".join(parts)

    @staticmethod
    def _get_existing_filter(
        memory: SharedMemory | None,
        resolved_urls: dict[str, str] | None,
    ) -> str | None:
        """Get existing WHERE clause from last executor query if applicable."""
        if not memory or not memory.last_query_result:
            return None

        lqr = memory.last_query_result
        expr = lqr.definition_expression
        if not expr or expr == "1=1":
            return None

        if resolved_urls and lqr.service_url:
            if lqr.service_url in resolved_urls.values():
                return expr

        return None

    @staticmethod
    def _get_previous_analysis_url(memory: SharedMemory | None) -> str | None:
        """Get the URL of the most recent spatial analysis result, if any.

        Uses the dedicated key stored by execute_chain() which survives
        executor overwrites to memory.last_query_result.
        """
        if not memory:
            return None
        return memory.user_preferences.get("last_analysis_result_url")

    @staticmethod
    def _humanize_gp_error(raw_error: str) -> str:
        """Extract a human-readable message from a GP error string.

        GP errors may contain JSON fragments like:
        '{"messageCode":"AO_1536","message":"...minimum of 60 points..."}'
        Extract just the 'message' field for user-facing narration.
        """
        import json as _json
        # The error may contain multiple JSON objects separated by '; '
        parts = raw_error.split("; ")
        messages = []
        for part in parts:
            part = part.strip()
            if part.startswith("{"):
                try:
                    parsed = _json.loads(part)
                    msg = parsed.get("message", part)
                    if msg and msg not in messages:
                        messages.append(msg)
                except (ValueError, KeyError):
                    if part not in messages:
                        messages.append(part)
            elif part and part not in ("Failed.", "Failed"):
                if part not in messages:
                    messages.append(part)
        return "; ".join(messages) if messages else raw_error

    def _get_portal_url(self, session_context: dict[str, Any]) -> str | None:
        """Extract portal URL from session context."""
        from app.config import get_settings
        settings = get_settings()
        portal_url = getattr(settings, "arcgis_portal_url", None)
        if portal_url:
            return portal_url
        return session_context.get("portal_url")
