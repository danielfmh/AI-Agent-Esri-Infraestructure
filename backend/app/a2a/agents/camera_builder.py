"""Camera actions, spotlight, action building, and narration for the Visualizer agent.

Extracted from visualizer.py to keep each module under ~400 lines.
Contains: camera action building, spotlight data, frontend action list, narration.
"""

import logging
from typing import Any

from app.shared.constants import MAX_SPOTLIGHT_ATTRS, SYSTEM_FIELDS_LOWER

logger = logging.getLogger(__name__)


def build_camera_action(
    extent: dict[str, Any] | None,
    camera_config: dict[str, Any],
    zoom_to_extent: bool,
) -> dict[str, Any] | None:
    """Build camera action from LLM decision and data extent.

    NO HARDCODING - The LLM decides zoom level via camera_config.
    We only calculate the center from extent.
    """
    if not extent or extent.get("xmin") is None:
        return None

    xmin, ymin = extent["xmin"], extent["ymin"]
    xmax, ymax = extent["xmax"], extent["ymax"]

    center = [(xmin + xmax) / 2, (ymin + ymax) / 2]

    final_zoom = camera_config.get("zoom", 10)

    return {
        "type": "goto",
        "target": {
            "center": center,
            "zoom": final_zoom,
            "heading": camera_config.get("heading", 0),
            "tilt": camera_config.get("tilt", 45),
        },
        "duration": camera_config.get("duration", 2000),
    }


def build_spotlight(
    feature: dict[str, Any],
    geo_data: dict[str, Any],
    camera_action: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Build spotlight data for single-feature results.

    Finds the best title by checking display_field first,
    then looking for any meaningful string attribute.
    Returns None if no valid coordinates found.
    """
    attrs = feature.get("attributes", {})
    geom = feature.get("geometry", {})
    display_field = geo_data.get("display_field", "")
    field_aliases = geo_data.get("field_aliases", {})

    # Find best title - use display_field from service metadata
    title = ""
    if display_field and attrs.get(display_field):
        title = str(attrs[display_field])

    # If no display_field, find first meaningful string attribute
    if not title:
        for key, val in attrs.items():
            if key.lower() not in SYSTEM_FIELDS_LOWER and isinstance(val, str) and len(val) > 2:
                title = val
                break

    # Get key attributes
    spotlight_attrs = []
    for key, val in attrs.items():
        if len(spotlight_attrs) >= MAX_SPOTLIGHT_ATTRS:
            break
        if key.lower() in SYSTEM_FIELDS_LOWER or val is None:
            continue

        formatted = str(val)
        if isinstance(val, float):
            formatted = f"{val:,.2f}"
        elif isinstance(val, int) and val > 1000:
            formatted = f"{val:,}"

        spotlight_attrs.append({
            "label": field_aliases.get(key, key),
            "value": formatted,
            "field": key,
        })

    # Extract coordinates — return None if no valid geometry
    coords = None
    if geom:
        if "x" in geom and "y" in geom:
            lng, lat = geom["x"], geom["y"]
            if not (lng == 0 and lat == 0):
                coords = {"longitude": lng, "latitude": lat}
        elif geom.get("type") == "Point" and geom.get("coordinates"):
            c = geom["coordinates"]
            if len(c) >= 2 and not (c[0] == 0 and c[1] == 0):
                coords = {"longitude": c[0], "latitude": c[1]}

    if coords is None:
        return None

    return {
        "title": title or "Ubicación",
        "attributes": spotlight_attrs,
        "coordinates": coords,
    }


def build_actions(viz_config: dict[str, Any]) -> list[dict[str, Any]]:
    """Build frontend actions from visualization config."""
    actions = []

    feature_layer = viz_config.get("feature_layer") or {}
    will_zoom = feature_layer.get("zoom_to_extent", False)
    is_spotlight = viz_config.get("is_spotlight", False)
    adding_layer = bool(viz_config.get("feature_layer"))

    # Camera move for non-spotlight (skip if zoom_to_extent handles it)
    if viz_config.get("camera_action") and not will_zoom and not is_spotlight:
        actions.append({
            "type": "camera_move",
            "payload": viz_config["camera_action"],
        })

    # Add FeatureLayer (renderer is already included in feature_layer config)
    if adding_layer:
        actions.append({
            "type": "add_feature_layer",
            "payload": viz_config["feature_layer"],
        })

    # Set symbology ONLY if NOT adding a new layer (re-visualize existing layer)
    if viz_config.get("symbology") and not adding_layer:
        symbology_payload = viz_config["symbology"]
        if feature_layer.get("geometry_type"):
            symbology_payload["geometry_type"] = feature_layer["geometry_type"]
        actions.append({
            "type": "set_symbology",
            "payload": symbology_payload,
        })

    # Spotlight: camera_move + show_spotlight AFTER layer is added
    if is_spotlight:
        if viz_config.get("camera_action"):
            actions.append({
                "type": "camera_move",
                "payload": viz_config["camera_action"],
            })
        if viz_config.get("spotlight_data"):
            actions.append({
                "type": "show_spotlight",
                "payload": viz_config["spotlight_data"],
            })

    return actions


def generate_narration(
    viz_config: dict[str, Any],
    llm_decision: dict[str, Any],
) -> str:
    """Return the LLM-generated insight as the narration.

    The LLM already produces a complete, proactive narration via the
    ``insight`` field.  We use it directly — no hardcoded templates.
    """
    insight = llm_decision.get("insight", "")
    if insight:
        return insight

    # Fallback only when LLM produced no insight at all
    count = viz_config.get("returned_count", 0)
    if count == 0:
        return "No hay elementos para mostrar en el mapa."
    return "Datos cargados en el mapa."
