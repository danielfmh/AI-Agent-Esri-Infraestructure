"""Tests for app/a2a/agents/renderer_builder.py — symbol fixing and normalization."""

import copy
import pytest

from app.a2a.agents.renderer_builder import (
    fix_symbol_for_geometry,
    make_symbol,
    normalize_class_breaks,
    get_default_symbology,
)


class TestFixSymbolForGeometry:
    def test_point_keeps_heatmap(self):
        decision = {
            "renderer": {
                "type": "heatmap",
                "colorStops": [{"ratio": 0, "color": [0, 0, 255]}],
                "radius": 10,
                "maxDensity": 0.05,
            }
        }
        result = fix_symbol_for_geometry(decision, "esriGeometryPoint")
        assert result["renderer"]["type"] == "heatmap"
        assert "colorStops" in result["renderer"]

    def test_polygon_converts_heatmap_to_simple(self):
        decision = {
            "renderer": {
                "type": "heatmap",
                "colorStops": [{"ratio": 0, "color": [0, 0, 255]}],
                "radius": 10,
                "maxDensity": 0.05,
            }
        }
        result = fix_symbol_for_geometry(decision, "esriGeometryPolygon")
        assert result["renderer"]["type"] == "simple"
        assert "colorStops" not in result["renderer"]
        assert "radius" not in result["renderer"]
        assert "maxDensity" not in result["renderer"]

    def test_point_with_simple_line_symbol_converted(self):
        decision = {
            "renderer": {
                "type": "simple",
                "symbol": {"type": "simple-line", "color": [255, 0, 0, 1], "width": 2},
            }
        }
        result = fix_symbol_for_geometry(decision, "esriGeometryPoint")
        assert result["renderer"]["symbol"]["type"] == "simple-marker"

    def test_polygon_with_simple_marker_converted(self):
        decision = {
            "renderer": {
                "type": "simple",
                "symbol": {"type": "simple-marker", "color": [0, 255, 0, 1], "size": 10},
            }
        }
        result = fix_symbol_for_geometry(decision, "esriGeometryPolygon")
        assert result["renderer"]["symbol"]["type"] == "simple-fill"

    def test_line_with_simple_marker_converted(self):
        decision = {
            "renderer": {
                "type": "simple",
                "symbol": {"type": "simple-marker", "color": [0, 0, 255, 1], "size": 8},
            }
        }
        result = fix_symbol_for_geometry(decision, "esriGeometryPolyline")
        assert result["renderer"]["symbol"]["type"] == "simple-line"

    def test_clustering_disabled_for_non_point(self):
        decision = {
            "renderer": {"type": "simple", "symbol": {"type": "simple-fill"}},
            "cluster": {"enabled": True},
        }
        result = fix_symbol_for_geometry(decision, "esriGeometryPolygon")
        assert result["cluster"]["enabled"] is False

    def test_clustering_kept_for_point(self):
        decision = {
            "renderer": {"type": "simple", "symbol": {"type": "simple-marker"}},
            "cluster": {"enabled": True},
        }
        result = fix_symbol_for_geometry(decision, "esriGeometryPoint")
        assert result["cluster"]["enabled"] is True

    def test_polygon_heatmap_fallback_has_symbol(self):
        """H1: Heatmap→simple fallback must include a valid symbol."""
        decision = {
            "renderer": {
                "type": "heatmap",
                "colorStops": [{"ratio": 0, "color": [0, 0, 255]}],
                "radius": 10,
            }
        }
        result = fix_symbol_for_geometry(decision, "esriGeometryPolygon")
        assert result["renderer"]["type"] == "simple"
        assert "symbol" in result["renderer"]
        assert result["renderer"]["symbol"]["type"] == "simple-fill"

    def test_line_heatmap_fallback_has_symbol(self):
        """H1: Heatmap→simple for lines must create simple-line symbol."""
        decision = {
            "renderer": {
                "type": "heatmap",
                "colorStops": [{"ratio": 0, "color": [0, 0, 255]}],
            }
        }
        result = fix_symbol_for_geometry(decision, "esriGeometryPolyline")
        assert result["renderer"]["type"] == "simple"
        assert result["renderer"]["symbol"]["type"] == "simple-line"


class TestMakeSymbol:
    def test_default_color(self):
        symbol = make_symbol("simple-marker", {})
        assert symbol["color"] == [0, 200, 255, 1]
        assert symbol["type"] == "simple-marker"

    def test_simple_fill(self):
        symbol = make_symbol("simple-fill", {"color": [255, 0, 0, 1]})
        assert symbol["type"] == "simple-fill"
        assert symbol["color"] == [255, 0, 0, 1]
        assert symbol["style"] == "solid"
        assert "outline" in symbol

    def test_simple_line(self):
        symbol = make_symbol("simple-line", {"color": [0, 255, 0, 1], "width": 3})
        assert symbol["type"] == "simple-line"
        assert symbol["width"] == 3


class TestNormalizeClassBreaks:
    def test_value_format_converted_to_min_max(self):
        decision = {
            "renderer": {
                "type": "class-breaks",
                "class_breaks": [
                    {"value": 10, "color": [0, 255, 0, 1], "label": "Low"},
                    {"value": 50, "color": [255, 255, 0, 1], "label": "Mid"},
                    {"value": 100, "color": [255, 0, 0, 1], "label": "High"},
                ],
            }
        }
        result = normalize_class_breaks(decision)
        breaks = result["renderer"]["class_breaks"]
        assert len(breaks) == 3
        # Sorted by value, converted to min/max
        assert breaks[0]["min"] == 0
        assert breaks[0]["max"] == 10
        assert breaks[1]["min"] == 10
        assert breaks[1]["max"] == 50

    def test_min_max_format_unchanged(self):
        decision = {
            "renderer": {
                "type": "class-breaks",
                "class_breaks": [
                    {"min": 0, "max": 10, "color": [0, 255, 0, 1]},
                    {"min": 10, "max": 50, "color": [255, 0, 0, 1]},
                ],
            }
        }
        original = copy.deepcopy(decision)
        result = normalize_class_breaks(decision)
        assert result["renderer"]["class_breaks"] == original["renderer"]["class_breaks"]

    def test_non_class_breaks_unchanged(self):
        decision = {"renderer": {"type": "simple"}}
        result = normalize_class_breaks(decision)
        assert result["renderer"]["type"] == "simple"

    def test_classBreaks_key_renamed(self):
        decision = {
            "renderer": {
                "type": "class-breaks",
                "classBreaks": [
                    {"min": 0, "max": 10, "color": [0, 255, 0, 1]},
                ],
            }
        }
        result = normalize_class_breaks(decision)
        assert "class_breaks" in result["renderer"]
        assert "classBreaks" not in result["renderer"]
