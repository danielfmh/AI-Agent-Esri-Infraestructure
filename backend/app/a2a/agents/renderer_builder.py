"""Renderer building and symbol fixing for the Visualizer agent.

Extracted from visualizer.py to keep each module under ~400 lines.
Contains: DEFAULT_SYMBOLOGY, symbol fixing, symbol creation, class-breaks normalization.
"""

import copy
import logging
from typing import Any

logger = logging.getLogger(__name__)

# Default symbology (fallback only)
DEFAULT_SYMBOLOGY = {
    "renderer": {
        "type": "simple",
        "symbol": {
            "type": "simple-marker",
            "style": "circle",
            "color": [0, 200, 255, 1],
            "size": 10,
            "outline": {"color": [255, 255, 255, 0.9], "width": 1.5}
        }
    },
    "cluster": {"enabled": False},
    "camera": {"zoom": 5, "tilt": 45, "duration": 2000},
    "popup": {"title_field": "OBJECTID", "label_field": "OBJECTID", "content_fields": []},
}


def get_default_symbology() -> dict[str, Any]:
    """Return a deep copy of the default symbology."""
    return copy.deepcopy(DEFAULT_SYMBOLOGY)


def fix_symbol_for_geometry(
    decision: dict[str, Any],
    geometry_type: str,
) -> dict[str, Any]:
    """Fix symbol type to match geometry.

    LLM might return wrong symbol type - this ensures compatibility.
    Fixes top-level symbol AND per-break/per-value symbols.
    """
    renderer = decision.get("renderer", {})

    # Map geometry to correct symbol type
    geometry_to_symbol = {
        "esriGeometryPoint": "simple-marker",
        "esriGeometryMultipoint": "simple-marker",
        "esriGeometryPolyline": "simple-line",
        "esriGeometryPolygon": "simple-fill",
    }

    # Heatmap: only valid for points, force to simple for other geometries
    if renderer.get("type") == "heatmap":
        if geometry_type != "esriGeometryPoint":
            logger.info(f"Heatmap invalid for {geometry_type}, falling back to simple")
            renderer["type"] = "simple"
            renderer.pop("colorStops", None)
            renderer.pop("radius", None)
            renderer.pop("maxDensity", None)
            renderer.pop("minDensity", None)
            # Ensure fallback has a valid symbol
            if "symbol" not in renderer:
                expected = geometry_to_symbol.get(geometry_type, "simple-marker")
                renderer["symbol"] = make_symbol(expected, {})
        else:
            # Heatmap doesn't need symbol fixing
            return decision

    expected_type = geometry_to_symbol.get(geometry_type, "simple-marker")

    # Fix top-level symbol
    _fix_single_symbol(renderer, expected_type, geometry_type)

    # Fix symbols in class_breaks
    for cb in renderer.get("class_breaks", []):
        if isinstance(cb, dict):
            if cb.get("symbol"):
                _fix_single_symbol(cb, expected_type, geometry_type)
            elif cb.get("color"):
                cb["symbol"] = make_symbol(expected_type, cb)

    # Fix symbols in unique_values
    for uv in renderer.get("unique_values", []):
        if isinstance(uv, dict):
            if uv.get("symbol"):
                _fix_single_symbol(uv, expected_type, geometry_type)
            elif uv.get("color"):
                uv["symbol"] = make_symbol(expected_type, uv)

    # Fix default_symbol
    if renderer.get("default_symbol"):
        ds = renderer["default_symbol"]
        if isinstance(ds, dict) and ds.get("type", "") != expected_type:
            renderer["default_symbol"] = make_symbol(expected_type, ds)

    decision["renderer"] = renderer

    # Disable clustering for non-point geometries
    if geometry_type != "esriGeometryPoint":
        if decision.get("cluster", {}).get("enabled", False):
            decision["cluster"] = {"enabled": False}

    return decision


def _fix_single_symbol(
    container: dict[str, Any],
    expected_type: str,
    geometry_type: str,
) -> None:
    """Fix a single symbol in a container (renderer, class_break, or unique_value)."""
    symbol = container.get("symbol", {})
    if not symbol:
        return

    current_type = symbol.get("type", "")

    if current_type == expected_type:
        return

    if current_type:
        logger.info(f"Fixing symbol: {current_type} -> {expected_type}")
    container["symbol"] = make_symbol(expected_type, symbol)


def make_symbol(expected_type: str, source_symbol: dict[str, Any]) -> dict[str, Any]:
    """Create a correctly-typed symbol from a source symbol's properties."""
    color = source_symbol.get("color", [0, 200, 255, 1])

    if expected_type == "simple-fill":
        return {
            "type": "simple-fill",
            "style": "solid",
            "color": color,
            "outline": {"type": "simple-line", "color": [80, 80, 80, 1], "width": 1},
        }
    elif expected_type == "simple-line":
        return {
            "type": "simple-line",
            "style": "solid",
            "color": color,
            "width": source_symbol.get("width") or source_symbol.get("size", 3) or 3,
        }
    else:
        return {
            "type": "simple-marker",
            "style": source_symbol.get("style", "circle"),
            "color": color,
            "size": source_symbol.get("size", 10),
            "outline": source_symbol.get("outline", {"color": [255, 255, 255, 0.9], "width": 1.5}),
        }


def normalize_class_breaks(decision: dict[str, Any]) -> dict[str, Any]:
    """Normalize class_breaks format from LLM.

    LLM might return various formats - standardize to expected structure.
    """
    renderer = decision.get("renderer", {})
    if renderer.get("type") != "class-breaks":
        return decision

    # Handle classBreaks vs class_breaks naming
    if "classBreaks" in renderer and "class_breaks" not in renderer:
        renderer["class_breaks"] = renderer.pop("classBreaks")

    class_breaks = renderer.get("class_breaks", [])
    if not class_breaks:
        return decision

    # Check if breaks have min/max or need conversion
    first = class_breaks[0]
    if isinstance(first, dict) and "min" in first and "max" in first:
        return decision

    # Convert from value format to min/max
    if isinstance(first, dict) and "value" in first:
        sorted_breaks = sorted(class_breaks, key=lambda x: x.get("value", 0))
        converted = []
        for i, cb in enumerate(sorted_breaks):
            min_val = sorted_breaks[i - 1].get("value", 0) if i > 0 else 0
            max_val = cb.get("value", 100)
            converted.append({
                "min": min_val,
                "max": max_val,
                "color": cb.get("color", [0, 200, 255, 1]),
                "size": cb.get("size", 6 + i * 4),
                "label": cb.get("label", f"{min_val} - {max_val}"),
            })
        renderer["class_breaks"] = converted

    decision["renderer"] = renderer
    return decision
