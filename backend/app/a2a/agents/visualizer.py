"""Visualizer Agent - Creates visualization configurations using LLM decisions.

Orchestrates the visualization pipeline: data context → LLM decision → config → actions.
Renderer/symbol logic lives in renderer_builder.py, camera/spotlight in camera_builder.py.
"""

import json
import logging
from pathlib import Path
from typing import Any

from app.services.llm.base import LLMProvider
from app.shared.constants import SYSTEM_FIELDS_LOWER

from ..base_agent import BaseA2AAgent
from ..registry import AgentContext, AgentResult
from ..memory import SharedMemory

from .renderer_builder import (
    DEFAULT_SYMBOLOGY,
    get_default_symbology,
    fix_symbol_for_geometry,
    normalize_class_breaks,
)
from .camera_builder import (
    build_camera_action,
    generate_narration,
)

logger = logging.getLogger(__name__)

# Load system prompt
PROMPT_PATH = Path(__file__).parent.parent / "prompts" / "visualizador.txt"
SYSTEM_PROMPT = PROMPT_PATH.read_text(encoding="utf-8") if PROMPT_PATH.exists() else ""


class VisualizerAgent(BaseA2AAgent):
    """Agent that creates visualization configurations.

    This agent:
    1. Receives data summary from Executor
    2. Uses LLM to decide visualization strategy
    3. Builds FeatureLayer configuration for frontend
    4. All decisions made by LLM - no hardcoded logic
    """

    def __init__(self, llm: LLMProvider):
        super().__init__("visualizer", llm)

    async def run(self, ctx: AgentContext) -> AgentResult:
        """Unified entry point - thin adapter over visualize()."""
        result = await self.visualize(
            user_message=ctx.user_message,
            plan_parameters=ctx.plan_parameters,
            memory=ctx.memory,
            geo_data=ctx.pipeline_data.get("geo_data"),
            session_context=ctx.session_context,
        )
        return AgentResult(success=True, data=result, narration=result.get("narration"))

    async def visualize(
        self,
        user_message: str,
        plan_parameters: dict[str, Any],
        memory: SharedMemory,
        geo_data: dict[str, Any] | None,
        session_context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create visualization configuration."""
        if not geo_data:
            return {
                "visualization_config": None,
                "narration": "No hay datos para visualizar.",
            }

        layer_type = plan_parameters.get("layer_type", geo_data.get("layer_type", "datos"))

        try:
            # Get LLM visualization decision
            llm_decision = await self._get_llm_decision(geo_data, layer_type, user_message)

            # Record decision
            self.record_decision(
                memory=memory,
                decision_type="visualization",
                input_context=f"{user_message} | {layer_type}",
                output=llm_decision,
                reasoning=llm_decision.get("reasoning", ""),
            )

            # Build visualization configuration
            viz_config = self._build_visualization(geo_data, layer_type, llm_decision)

            # Generate narration
            narration = generate_narration(viz_config, llm_decision)

            # Agent returns visualization_config only.
            # The graph transit layer builds frontend actions.
            result_out: dict[str, Any] = {
                "visualization_config": viz_config,
                "narration": narration,
            }
            if llm_decision.get("confidence") is not None:
                result_out["confidence"] = llm_decision["confidence"]
            return result_out

        except Exception as e:
            logger.exception(f"[Visualizer] Error: {e}")
            return {
                "visualization_config": None,
                "narration": f"Error al generar visualización: {str(e)}",
            }

    async def _get_llm_decision(
        self,
        geo_data: dict[str, Any],
        layer_type: str,
        user_message: str,
    ) -> dict[str, Any]:
        """Get LLM decision for visualization."""
        filtered_count = geo_data.get("filtered_count", geo_data.get("count", 0))
        metadata = geo_data.get("metadata", {})
        field_statistics = geo_data.get("field_statistics", {})
        categorical_values = geo_data.get("categorical_field_values", {})
        field_aliases = geo_data.get("field_aliases", {})
        geometry_type = metadata.get("geometry_type", "esriGeometryPoint")

        applied_filter = geo_data.get("applied_filter")
        filter_field = geo_data.get("filter_field")

        # Build numeric fields info
        numeric_fields = []
        for field_name, stats in field_statistics.items():
            if field_name.lower() in SYSTEM_FIELDS_LOWER:
                continue
            numeric_fields.append({
                "name": field_name,
                "alias": field_aliases.get(field_name, field_name),
                "min": stats.get("min"),
                "max": stats.get("max"),
            })

        # Build categorical fields info
        categorical_fields = []
        for field_name, values in categorical_values.items():
            if field_name.lower() in SYSTEM_FIELDS_LOWER:
                continue
            if field_name.lower().endswith("_id") or field_name.lower() == "id":
                continue
            if len(values) <= 15:
                categorical_fields.append({
                    "name": field_name,
                    "alias": field_aliases.get(field_name, field_name),
                    "unique_values": values[:10],
                    "total_unique_count": len(values),
                })

        # Build geometry-specific note
        geometry_note = ""
        if geometry_type == "esriGeometryPolyline":
            geometry_note = "- Geometría LÍNEAS: usa simple-line con width, NO clustering"
        elif geometry_type == "esriGeometryPolygon":
            geometry_note = "- Geometría POLÍGONOS: usa simple-fill, NO clustering"

        # Build filter context
        filter_context = ""
        if applied_filter and filter_field:
            filter_context = f"""
FILTRO APLICADO: {applied_filter}
CAMPO FILTRADO: {filter_field}
⚠️ NO uses unique-value en el campo "{filter_field}" - todos los elementos tienen el mismo valor.
   Busca OTRO campo para clasificar o usa renderer "simple".
"""

        # Extent info for camera
        extent = geo_data.get("extent", {})
        extent_info = ""
        if extent and extent.get("xmin") is not None:
            xmin, ymin = extent.get("xmin", 0), extent.get("ymin", 0)
            xmax, ymax = extent.get("xmax", 0), extent.get("ymax", 0)
            span_x = abs(xmax - xmin)
            span_y = abs(ymax - ymin)
            extent_info = f"""
EXTENSIÓN GEOGRÁFICA (para decidir zoom de cámara):
- Span horizontal: {span_x:.4f} grados
- Span vertical: {span_y:.4f} grados
- Decide un zoom apropiado: spans grandes (>10) = zoom bajo (2-5), spans pequeños (<1) = zoom alto (10-15)
"""

        # Visualization hints
        visualization_field = geo_data.get("visualization_field")
        visualization_hint = geo_data.get("visualization_hint")
        group_by_stats = geo_data.get("group_by_stats")

        viz_field_note = ""
        if visualization_field:
            viz_field_note = f'\nCAMPO RECOMENDADO POR EL CONSULTOR: "{visualization_field}"\nUsa este campo para la visualización a menos que el usuario pida otro explícitamente.\n'
        viz_hint_note = ""
        if visualization_hint:
            viz_hint_note = f'\nHINT DE VISUALIZACIÓN DEL PLANNER: "{visualization_hint}"\n'
        group_by_note = ""
        if group_by_stats:
            group_by_note = f"\nESTADÍSTICAS GROUP BY (distribución):\n{json.dumps(group_by_stats[:15], indent=2, ensure_ascii=False)}\nIncluye estos datos en el insight para mostrar la distribución.\n"

        data_context = f"""
SOLICITUD DEL USUARIO: "{user_message}"

DATOS:
- Total de elementos (filtrados): {filtered_count}
- Tipo de geometría: {geometry_type}
- Tipo de capa: {layer_type}
{geometry_note}
{filter_context}
{viz_field_note}
{viz_hint_note}
{group_by_note}
{extent_info}

CAMPOS NUMÉRICOS ANALIZADOS (usar class-breaks, rangos de min a max):
{json.dumps(numeric_fields, indent=2, ensure_ascii=False) if numeric_fields else "Ninguno"}

CAMPOS CATEGÓRICOS ANALIZADOS (usar unique-value SOLO si total_unique_count <= 15):
{json.dumps(categorical_fields, indent=2, ensure_ascii=False) if categorical_fields else "Ninguno"}

INSTRUCCIONES:
- Si hay CAMPO RECOMENDADO, úsalo para la visualización
- Si hay HINT DE VISUALIZACIÓN con "heatmap"/"mapa de calor" Y geometría es punto → usa renderer heatmap
- Para campos numéricos: usa class-breaks con rangos de min a max
- Para campos categóricos con <=15 valores: usa unique-value con los valores exactos
- Para campos con >15 valores únicos o identificadores: usa simple
- Si hay un FILTRO APLICADO, NO uses unique-value en ese campo
- Puedes agregar visual_variables (size, color, opacity) a cualquier renderer
- El insight debe mencionar los {filtered_count} elementos
- Decide el zoom de cámara basándote en la extensión geográfica
- Incluye confidence (0-1) y suggested_next_steps (2-3 acciones)
"""

        try:
            decision = await self.llm_structured(SYSTEM_PROMPT, data_context)

            if "renderer" not in decision:
                decision["renderer"] = DEFAULT_SYMBOLOGY["renderer"]

            decision = fix_symbol_for_geometry(decision, geometry_type)
            decision = normalize_class_breaks(decision)

            return decision

        except (json.JSONDecodeError, KeyError, ValueError, TypeError) as e:
            logger.warning(f"LLM decision failed: {e}, using defaults")
            default = get_default_symbology()
            return fix_symbol_for_geometry(default, geometry_type)

    def _build_visualization(
        self,
        geo_data: dict[str, Any],
        layer_type: str,
        llm_decision: dict[str, Any],
    ) -> dict[str, Any]:
        """Build FeatureLayer visualization configuration."""
        service_url = geo_data.get("service_url")
        if not service_url:
            logger.warning("No service_url - cannot create FeatureLayer")
            return {"use_feature_layer": False}

        features = geo_data.get("features", [])
        returned_count = geo_data.get("count", len(features))
        filtered_count = geo_data.get("filtered_count", returned_count)
        metadata = geo_data.get("metadata", {})
        extent = geo_data.get("extent")
        definition_expression = geo_data.get("definition_expression", "1=1")
        display_field = geo_data.get("display_field", "")
        geometry_type = metadata.get("geometry_type", "esriGeometryPoint")

        renderer_config = llm_decision.get("renderer", DEFAULT_SYMBOLOGY["renderer"])
        cluster_config = llm_decision.get("cluster", {"enabled": False})
        camera_config = llm_decision.get("camera", DEFAULT_SYMBOLOGY["camera"])
        popup_config = llm_decision.get("popup", DEFAULT_SYMBOLOGY["popup"])
        elevation_info = llm_decision.get("elevation_info", {"mode": "on-the-ground"})
        if "Point" in geometry_type:
            elevation_info = {"mode": "relative-to-ground"}
        zoom_to_extent = llm_decision.get("zoom_to_extent", filtered_count <= 20)

        feature_layer = {
            "service_url": service_url,
            "definition_expression": definition_expression,
            "layer_type": layer_type,
            "display_field": display_field,
            "geometry_type": geometry_type,
            "renderer": renderer_config,
            "cluster": cluster_config,
            "popup_template": {
                "title_field": popup_config.get("title_field", display_field or "OBJECTID"),
                "priority_fields": [],
                "field_aliases": geo_data.get("field_aliases", {}),
            },
            "filtered_count": filtered_count,
            "elevation_info": elevation_info,
            "opacity": llm_decision.get("opacity", 1.0),
            "zoom_to_extent": zoom_to_extent,
            "label_field": popup_config.get("label_field") or display_field,
            "labels_visible": True,
        }

        camera_action = build_camera_action(extent, camera_config, zoom_to_extent)

        # Agent returns viz_config. Spotlight detection is done by the
        # graph transit layer (routing/presentation concern, not agent).
        return {
            "feature_layer": feature_layer,
            "use_feature_layer": True,
            "camera_action": camera_action,
            "camera_config": camera_config,
            "symbology": {
                "layer_type": layer_type,
                "renderer": renderer_config,
                "cluster": cluster_config,
                "popup": popup_config,
                "reasoning": llm_decision.get("reasoning", ""),
                "insight": llm_decision.get("insight", ""),
            },
            "clear_previous": False,
            "filtered_count": filtered_count,
            "returned_count": returned_count,
            "is_spotlight": False,
            "spotlight_data": None,
            "markers": [],
            "highlight_ids": [f.get("id") for f in features[:5]],
        }
