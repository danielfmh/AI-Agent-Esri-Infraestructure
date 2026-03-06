"""Statistics, metadata, and response transformation for data agents.

Shared infrastructure for preparing geo_data consumed by the Visualizer.
Used by:
- Executor: after querying a regular Feature Service
- Graph (spatial nodes): after SpatialAnalyst creates a temp Feature Service

Contains: metadata caching, categorical values, count/stats, GROUP BY, transform,
          enrich_result_service (shared A2A contract fulfillment).
"""

import asyncio
import logging
from typing import Any

from app.services.arcgis.client import ArcGISClient
from app.services.arcgis.service_registry import ServiceConfig
from app.shared.constants import (
    SYSTEM_FIELDS,
    MAX_CATEGORICAL_FIELDS,
    MAX_DISTINCT_VALUES,
    MAX_NUMERIC_FIELDS_FOR_STATS,
)

logger = logging.getLogger(__name__)


async def get_metadata_cached(
    client: ArcGISClient,
    service_url: str,
    memory: Any,
) -> dict[str, Any]:
    """Get metadata with caching."""
    cached = memory.get_cached_metadata(service_url)
    if cached:
        return cached

    try:
        metadata = await client.get_service_metadata(service_url)
        memory.cache_service_metadata(service_url, metadata)
        return metadata
    except Exception as e:
        logger.error(f"Failed to fetch metadata for {service_url}: {e}")
        raise ValueError(f"Cannot proceed without service metadata: {e}") from e


async def get_categorical_values(
    client: ArcGISClient,
    service_url: str,
    metadata: dict[str, Any],
) -> dict[str, list[Any]]:
    """Get distinct values for categorical fields."""
    categorical_values: dict[str, list[Any]] = {}

    string_fields = []
    for field in metadata.get("fields", []):
        field_name = field.get("name", "")
        field_type = field.get("type", "")
        if field_name.upper() in SYSTEM_FIELDS:
            continue
        if "String" in field_type or field_type == "esriFieldTypeString":
            string_fields.append(field_name)

    # Query all string fields up to the limit - the LLM decides which are useful
    fields_to_query = string_fields[:MAX_CATEGORICAL_FIELDS]
    if not fields_to_query:
        return categorical_values

    async def fetch_distinct(field_name: str) -> tuple[str, list[Any]]:
        values = await client.get_distinct_values(
            service_url=service_url,
            field=field_name,
            max_values=MAX_DISTINCT_VALUES,
        )
        return field_name, values or []

    results = await asyncio.gather(
        *[fetch_distinct(f) for f in fields_to_query],
        return_exceptions=True
    )

    for result in results:
        if isinstance(result, Exception):
            continue
        field_name, values = result
        if values:
            categorical_values[field_name] = values

    return categorical_values


async def get_count_and_stats(
    client: ArcGISClient,
    service_url: str,
    where_clause: str,
    metadata: dict[str, Any],
) -> tuple[int, dict[str, dict[str, float]]]:
    """Get count and statistics in parallel."""
    # Identify numeric fields
    numeric_fields = []
    for field in metadata.get("fields", []):
        field_name = field.get("name", "")
        field_type = field.get("type", "").replace("esriFieldType", "").lower()
        if field_name.upper() in SYSTEM_FIELDS:
            continue
        if field_type in ("double", "single", "integer", "smallinteger"):
            numeric_fields.append(field_name)

    async def get_count() -> int:
        try:
            return await client.get_feature_count(service_url, where_clause)
        except Exception:
            logger.warning(f"Failed to get count for {service_url}", exc_info=True)
            return 0

    async def get_statistics() -> dict[str, dict[str, float]]:
        if not numeric_fields:
            return {}

        try:
            out_statistics = []
            for field in numeric_fields[:MAX_NUMERIC_FIELDS_FOR_STATS]:
                out_statistics.extend([
                    {"statisticType": "MIN", "onStatisticField": field, "outStatisticFieldName": f"{field}_min"},
                    {"statisticType": "MAX", "onStatisticField": field, "outStatisticFieldName": f"{field}_max"},
                    {"statisticType": "AVG", "onStatisticField": field, "outStatisticFieldName": f"{field}_avg"},
                    {"statisticType": "COUNT", "onStatisticField": field, "outStatisticFieldName": f"{field}_count"},
                    {"statisticType": "SUM", "onStatisticField": field, "outStatisticFieldName": f"{field}_sum"},
                ])

            stats_result = await client.aggregate_statistics(
                service_url=service_url,
                where=where_clause,
                out_statistics=out_statistics,
            )

            field_statistics: dict[str, dict[str, float]] = {}
            if stats_result.get("features"):
                attrs = stats_result["features"][0].get("attributes", {})
                for field in numeric_fields[:MAX_NUMERIC_FIELDS_FOR_STATS]:
                    min_val = attrs.get(f"{field}_min")
                    max_val = attrs.get(f"{field}_max")
                    avg_val = attrs.get(f"{field}_avg")
                    count_val = attrs.get(f"{field}_count")
                    sum_val = attrs.get(f"{field}_sum")
                    if min_val is not None or max_val is not None:
                        field_statistics[field] = {
                            "min": min_val if min_val is not None else max_val,
                            "max": max_val if max_val is not None else min_val,
                            "avg": avg_val,
                            "count": count_val,
                            "sum": sum_val,
                        }
            return field_statistics
        except Exception as e:
            logger.warning(f"Could not get statistics: {e}")
            return {}

    return await asyncio.gather(get_count(), get_statistics())


async def get_group_by_stats(
    client: ArcGISClient,
    service_url: str,
    where_clause: str,
    group_by_field: str,
) -> list[dict[str, Any]] | None:
    """Get COUNT grouped by a field for analytics."""
    try:
        out_statistics = [
            {"statisticType": "COUNT", "onStatisticField": group_by_field, "outStatisticFieldName": "count_per_group"},
        ]
        stats_result = await client.aggregate_statistics(
            service_url=service_url,
            where=where_clause,
            out_statistics=out_statistics,
            group_by_fields=group_by_field,
        )
        if stats_result.get("features"):
            groups = []
            for f in stats_result["features"]:
                attrs = f.get("attributes", {})
                groups.append({
                    "value": attrs.get(group_by_field),
                    "count": attrs.get("count_per_group", 0),
                })
            groups.sort(key=lambda x: x["count"], reverse=True)
            return groups
    except Exception as e:
        logger.warning(f"GROUP BY stats failed: {e}")
    return None


def transform_response(
    result: dict[str, Any],
    service_config: ServiceConfig,
    metadata: dict[str, Any],
    service_url: str,
    where_clause: str,
    filtered_count: int,
    field_statistics: dict[str, dict[str, float]],
    categorical_values: dict[str, list[Any]],
    result_record_count: int,
    order_by_fields: str | None,
    filter_field: str | None,
    visualization_field: str | None = None,
    visualization_hint: str | None = None,
    group_by_stats: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Transform ArcGIS response to consistent format."""
    features = result.get("features", [])
    extent = result.get("extent")

    # Get display field and aliases
    display_field = metadata.get("displayField", "") if metadata else ""
    field_aliases: dict[str, str] = {}
    if metadata:
        for field in metadata.get("fields", []):
            field_aliases[field.get("name", "")] = field.get("alias", field.get("name", ""))

    # Transform features (only keep 5 samples)
    transformed_features = []
    for feature in features[:5]:
        attrs = feature.get("attributes", {})

        # Determine best name
        feature_name = None
        if display_field and display_field in attrs:
            feature_name = attrs[display_field]
        else:
            for name_field in ["name", "NAME", "title", "TITLE", "place", "PLACE"]:
                if name_field in attrs and attrs[name_field]:
                    feature_name = attrs[name_field]
                    break

        transformed_features.append({
            "id": attrs.get("OBJECTID") or attrs.get("FID") or len(transformed_features),
            "attributes": attrs,
            "geometry": feature.get("geometry"),
            "name": feature_name,
        })

    # Build definition expression
    definition_expression = where_clause
    objectid_field = metadata.get("objectIdField", "OBJECTID") if metadata else "OBJECTID"

    # Use OBJECTID filter for intentional "top N" subsets
    is_top_n = (
        features
        and result_record_count
        and result_record_count < filtered_count
        and result_record_count < 50
    )
    if is_top_n:
        object_ids = []
        for feature in features:
            attrs = feature.get("attributes", {})
            oid = attrs.get(objectid_field) or attrs.get("OBJECTID") or attrs.get("FID")
            if oid is not None:
                object_ids.append(str(oid))

        if object_ids:
            oid_filter = f"{objectid_field} IN ({','.join(object_ids)})"
            if where_clause and where_clause != "1=1":
                definition_expression = f"({where_clause}) AND {oid_filter}"
            else:
                definition_expression = oid_filter
            # Update count to match the actual displayed set
            filtered_count = len(object_ids)

    # Build metadata summary
    geometry_type = metadata.get("geometryType", "") if metadata else ""
    numeric_fields = []
    string_fields = []
    date_fields = []

    if metadata:
        for field in metadata.get("fields", []):
            field_name = field.get("name", "")
            field_type = field.get("type", "").replace("esriFieldType", "").lower()
            if field_name.upper() in SYSTEM_FIELDS:
                continue
            if field_type in ("double", "single", "integer", "smallinteger"):
                numeric_fields.append(field_name)
            elif field_type == "date":
                date_fields.append(field_name)
            elif field_type == "string":
                string_fields.append(field_name)

    return {
        "features": transformed_features,
        "count": filtered_count,
        "filtered_count": filtered_count,
        "service": service_config.name,
        "service_url": service_url,
        "definition_expression": definition_expression,
        "layer_type": service_config.name.lower().replace(" ", "_"),
        "display_field": display_field,
        "field_aliases": field_aliases,
        "extent": extent,
        "field_statistics": field_statistics,
        "categorical_field_values": categorical_values,
        # Filter context for Visualizer
        "applied_filter": where_clause if where_clause != "1=1" else None,
        "filter_field": filter_field,
        # Visualization hints from Planner/Executor for Visualizer
        "visualization_field": visualization_field,
        "visualization_hint": visualization_hint,
        # GROUP BY stats for analyze intent
        "group_by_stats": group_by_stats,
        "metadata": {
            "geometry_type": geometry_type,
            "object_id_field": objectid_field,
            "display_field": display_field,
            "numeric_fields": numeric_fields,
            "date_fields": date_fields,
            "string_fields": string_fields,
        },
        "pagination": {
            "offset": 0,
            "limit": result_record_count,
            "returned": len(features),
            "total": filtered_count,
            "hasMore": len(features) < filtered_count,
        },
    }


# ---------------------------------------------------------------------------
# Shared enrichment — A2A contract between data-producing agents & Visualizer
# ---------------------------------------------------------------------------

async def enrich_result_service(
    service_url: str,
    token: str,
    memory: Any,
    layer_type: str = "",
    where: str = "1=1",
    visualization_hint: str | None = None,
) -> dict[str, Any]:
    """Enrich a Feature Service URL into a complete geo_data dict.

    Shared infrastructure that fulfils the Visualizer's input contract.
    Queries the service for metadata, count, field statistics, and categorical
    values — the same data the Executor produces via transform_response().

    Used by graph nodes after the SpatialAnalyst creates a result service.

    Args:
        service_url: Full URL to the Feature Service layer
        token: ArcGIS auth token
        memory: SharedMemory instance (for metadata caching)
        layer_type: Human-readable layer name (e.g. "hospitales")
        where: SQL WHERE clause applied to the result
        visualization_hint: Optional hint from the Planner

    Returns:
        geo_data dict matching the Visualizer's expected input format.
    """
    client = ArcGISClient(token=token)

    # 1. Metadata (cached via SharedMemory)
    metadata = await get_metadata_cached(client, service_url, memory)

    # 2. Count + numeric stats (parallel)
    count, field_statistics = await get_count_and_stats(
        client, service_url, where, metadata,
    )

    # 3. Categorical values
    categorical_values = await get_categorical_values(
        client, service_url, metadata,
    )

    # 4. Derive field classification from metadata
    geometry_type = metadata.get("geometryType", "")
    display_field = metadata.get("displayField", "")
    object_id_field = metadata.get("objectIdField", "OBJECTID")

    field_aliases: dict[str, str] = {}
    numeric_fields: list[str] = []
    string_fields: list[str] = []
    date_fields: list[str] = []

    for field in metadata.get("fields", []):
        fname = field.get("name", "")
        ftype = field.get("type", "").replace("esriFieldType", "").lower()
        field_aliases[fname] = field.get("alias", fname)

        if fname.upper() in SYSTEM_FIELDS:
            continue
        if ftype in ("double", "single", "integer", "smallinteger"):
            numeric_fields.append(fname)
        elif ftype == "string":
            string_fields.append(fname)
        elif ftype == "date":
            date_fields.append(fname)

    logger.info(
        f"[enrich_result_service] {service_url}: "
        f"count={count}, geom={geometry_type}, "
        f"numeric={len(numeric_fields)}, string={len(string_fields)}, "
        f"stats={len(field_statistics)}, categorical={len(categorical_values)}"
    )

    return {
        "count": count,
        "filtered_count": count,
        "service_url": service_url,
        "definition_expression": where,
        "layer_type": layer_type,
        "display_field": display_field,
        "field_aliases": field_aliases,
        "field_statistics": field_statistics,
        "categorical_field_values": categorical_values,
        "visualization_hint": visualization_hint,
        "features": [],
        "metadata": {
            "geometry_type": geometry_type,
            "object_id_field": object_id_field,
            "display_field": display_field,
            "numeric_fields": numeric_fields,
            "date_fields": date_fields,
            "string_fields": string_fields,
        },
    }
