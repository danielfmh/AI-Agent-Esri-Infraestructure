"""Query decision and execution helpers for the Executor agent.

Extracted from executor.py to keep each module under ~400 lines.
Contains: LLM query decision, spatial/regular query execution, retry logic.
"""

import logging
import re
from typing import Any, Callable, Awaitable

from app.services.arcgis.client import ArcGISClient
from app.shared.constants import MAX_QUERY_RETRIES

logger = logging.getLogger(__name__)


async def get_llm_query_decision(
    llm_structured: Callable[..., Awaitable[dict[str, Any]]],
    user_message: str,
    plan_parameters: dict[str, Any],
    metadata: dict[str, Any],
    fields_info: str,
    memory: Any,
    session_context: dict[str, Any] | None,
    system_prompt: str,
) -> dict[str, Any]:
    """Use LLM to decide query parameters.

    Receives high-level hints from Planner and builds actual SQL query.
    """
    # Get current filter ONLY if refining existing query
    is_refinement = plan_parameters.get("refine_existing", False)
    current_filter = "1=1"
    if is_refinement:
        selected_layer = memory.get_selected_layer()
        if selected_layer:
            current_filter = selected_layer.definition_expression

    # Extract hints from Planner (new A2A format)
    filter_hint = plan_parameters.get("filter_hint") or plan_parameters.get("filters", {})
    limit_hint = plan_parameters.get("limit_hint", "no especificado")
    visualization_hint = plan_parameters.get("visualization_hint")

    # Build context for LLM - pass filter_hint as-is, the prompt handles the rules
    context = f"""## Solicitud del Usuario
{user_message}

## Hints del Planner (traducir a query técnica)
- filter_hint: {filter_hint if filter_hint else "null (sin filtro)"}
- limit_hint: {limit_hint}
- visualization_hint: {visualization_hint or "no especificado"}
- Es refinamiento: {"Sí" if is_refinement else "No"}

## Filtro Actual (si es refinamiento)
`{current_filter}`
{"Combina el filtro existente con el nuevo usando AND" if is_refinement and current_filter != "1=1" else ""}

## Metadatos REALES del Servicio
{fields_info}

## Info del Servicio
- Nombre: {metadata.get('name', plan_parameters.get('layer_type', 'unknown'))}
- layer_type: {plan_parameters.get('layer_type', 'unknown')}
- maxRecordCount: {metadata.get('maxRecordCount', 1000)}
"""

    try:
        result = await llm_structured(system_prompt, context)

        # Validate and fill defaults
        result.setdefault("where_clause", "1=1")
        result.setdefault("order_by_fields", None)
        result.setdefault("result_record_count", 50)
        result.setdefault("out_fields", "*")

        return result
    except Exception as e:
        logger.warning(f"LLM query decision failed: {e}")
        return {
            "where_clause": "1=1",
            "order_by_fields": None,
            "result_record_count": 50,
            "reasoning": f"LLM error: {str(e)}, using defaults",
        }


def validate_order_by(order_by_fields: str | None, field_names: list[str]) -> str | None:
    """Validate that order_by field exists in service."""
    if not order_by_fields or not field_names:
        return None

    parts = order_by_fields.strip().split()
    field_name = parts[0] if parts else ""
    direction = parts[1].upper() if len(parts) > 1 else "ASC"

    if direction not in ("ASC", "DESC"):
        direction = "ASC"

    matching = next(
        (f for f in field_names if f.lower() == field_name.lower()),
        None
    )

    if matching:
        return f"{matching} {direction}"

    logger.warning(f"ORDER BY field '{field_name}' not found, ignoring")
    return None


def _build_out_fields(field_names: list[str] | None) -> str:
    """Build out_fields param from known field names, falling back to '*'."""
    if field_names:
        return ",".join(field_names)
    return "*"


async def execute_spatial_query(
    client: ArcGISClient,
    service_url: str,
    location: str,
    where_clause: str,
    result_record_count: int,
    order_by_fields: str | None,
    buffer_meters: int | None,
    field_names: list[str] | None = None,
) -> dict[str, Any]:
    """Execute a spatial query with geocoding.

    DRAFT: This method is a placeholder for a future GeocodingAgent /
    SpatialAnalysisAgent.  For now it falls back to a regular attribute
    query so the pipeline never crashes.
    """
    logger.warning(
        "[Executor] _execute_spatial_query is DRAFT — spatial queries are "
        "not yet supported. Falling back to regular attribute query."
    )
    return await client.query_feature_service(
        service_url=service_url,
        where=where_clause,
        out_fields=_build_out_fields(field_names),
        return_geometry=True,
        result_record_count=result_record_count,
        **({"orderByFields": order_by_fields} if order_by_fields else {})
    )


async def execute_regular_query(
    client: ArcGISClient,
    service_url: str,
    where_clause: str,
    result_record_count: int,
    order_by_fields: str | None,
    fields_info: str,
    user_message: str,
    llm_structured: Callable[..., Awaitable[dict[str, Any]]],
    field_names: list[str] | None = None,
) -> dict[str, Any]:
    """Execute a regular query with retry logic."""
    out_fields = _build_out_fields(field_names)
    for attempt in range(MAX_QUERY_RETRIES + 1):
        try:
            return await client.query_feature_service(
                service_url=service_url,
                where=where_clause,
                out_fields=out_fields,
                return_geometry=True,
                result_record_count=result_record_count,
                **({"orderByFields": order_by_fields} if order_by_fields else {})
            )
        except ValueError as e:
            if attempt < MAX_QUERY_RETRIES:
                # Try LLM correction
                correction = await get_llm_correction(
                    llm_structured, str(e), where_clause, fields_info, user_message
                )
                if correction.get("can_fix") and correction.get("corrected_where"):
                    where_clause = correction["corrected_where"]
                    continue
            raise

    # Unreachable: loop always exits via return or raise
    return {"features": [], "count": 0}  # pragma: no cover


async def get_llm_correction(
    llm_structured: Callable[..., Awaitable[dict[str, Any]]],
    error_message: str,
    failed_where: str,
    fields_info: str,
    user_message: str,
) -> dict[str, Any]:
    """Use LLM to correct a failed query."""
    prompt = f"""Analiza este error de query ArcGIS y decide si puedes corregirlo.

## Error de ArcGIS:
{error_message}

## WHERE clause que falló:
{failed_where}

## Campos disponibles:
{fields_info}

## Solicitud original:
{user_message}

Responde con JSON:
{{
    "can_fix": true o false,
    "corrected_where": "WHERE clause corregido" o null,
    "reasoning": "explicación"
}}"""

    try:
        return await llm_structured(
            "Eres un experto en SQL de ArcGIS. Corrige queries fallidas. Responde solo JSON.",
            prompt
        )
    except Exception:
        return {"can_fix": False}


def extract_filter_field(where_clause: str) -> str | None:
    """Extract the primary field being filtered from a WHERE clause.

    Examples:
        "nombre_de_ = 'Ambulancias'" -> "nombre_de_"
        "tipo IN ('A', 'B')" -> "tipo"
        "campo > 10 AND campo < 100" -> "campo"
        "1=1" -> None
    """
    if not where_clause or where_clause.strip() == "1=1":
        return None

    cleaned = where_clause.strip()

    # Common patterns: field = 'value', field IN (...), field LIKE ...
    patterns = [
        r"^(\w+)\s*=\s*'",              # field = 'value'
        r"^(\w+)\s*=\s*\d",             # field = 123
        r"^(\w+)\s+IN\s*\(",            # field IN (...)
        r"^(\w+)\s+NOT\s+IN\s*\(",      # field NOT IN (...)
        r"^(\w+)\s+LIKE\s+",            # field LIKE ...
        r"^(\w+)\s+NOT\s+LIKE\s+",      # field NOT LIKE ...
        r"^(\w+)\s+BETWEEN\s+",         # field BETWEEN x AND y
        r"^(\w+)\s*[<>!]=?\s*",         # field > x, field <= x, field != x
        r"^(\w+)\s+IS\s+",             # field IS NULL / IS NOT NULL
        r"^\((\w+)\s*[=<>!]",           # (field = 'value') AND ...
        r"^\(?\s*(\w+)\s+IN\s*\(",      # (field IN (...))
    ]

    for pattern in patterns:
        match = re.search(pattern, cleaned, re.IGNORECASE)
        if match:
            return match.group(1)

    return None
