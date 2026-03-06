"""Tests for spatial analyst guardrails and validation."""

import pytest

from app.a2a.agents.spatial_analyst import (
    SpatialAnalystAgent,
    _TOOL_RESULT_PARAM,
    _PARAM_VALUE_FIXES,
    _GEOM_POINT,
    _GEOM_POLYGON,
    _GEOM_LINE,
    _build_geometry_lookup,
    _resolve_layer_geometry,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def agent():
    """Create a SpatialAnalystAgent with a dummy LLM (not used in these tests)."""
    return SpatialAnalystAgent(llm=None)


def _make_metadata(geom_type: str) -> dict:
    # ArcGIS REST API uses camelCase "geometryType"
    return {"geometryType": geom_type, "fields": []}


POINT_URL = "https://example.com/FeatureServer/0"
POLYGON_URL = "https://example.com/FeatureServer/1"
LINE_URL = "https://example.com/FeatureServer/2"


# ---------------------------------------------------------------------------
# validate_chain — Geometry compatibility
# ---------------------------------------------------------------------------

class TestValidateChain:
    """Tests for validate_chain() geometry guardrail."""

    def test_simple_buffer_on_points_is_valid(self, agent):
        chain = [{"tool": "CreateBuffers", "params": {"inputLayer": {"url": POINT_URL}}, "result_param": "bufferLayer"}]
        metadata = {POINT_URL: _make_metadata(_GEOM_POINT)}
        result = agent.validate_chain(chain, metadata, {})
        assert result["valid"] is True

    def test_overlay_point_point_gives_feedback(self, agent):
        chain = [{
            "tool": "OverlayLayers",
            "params": {
                "inputLayer": {"url": POINT_URL},
                "overlayLayer": {"url": POLYGON_URL},  # This is fine
            },
            "overlayType": "Intersect",
            "result_param": "outputLayer",
        }]
        metadata = {
            POINT_URL: _make_metadata(_GEOM_POINT),
            POLYGON_URL: _make_metadata(_GEOM_POLYGON),
        }
        result = agent.validate_chain(chain, metadata, {})
        assert result["valid"] is True

    def test_overlay_two_points_gives_feedback(self, agent):
        """Two point layers in OverlayLayers(Intersect) should flag feedback."""
        chain = [{
            "tool": "OverlayLayers",
            "params": {
                "inputLayer": {"url": POINT_URL},
                "overlayLayer": {"url": "https://example.com/FeatureServer/3"},
                "overlayType": "Intersect",
            },
            "result_param": "outputLayer",
        }]
        metadata = {
            POINT_URL: _make_metadata(_GEOM_POINT),
            "https://example.com/FeatureServer/3": _make_metadata(_GEOM_POINT),
        }
        result = agent.validate_chain(chain, metadata, {})
        assert result["valid"] is False
        assert result.get("feedback") is not None

    def test_dissolve_on_points_gives_error(self, agent):
        """DissolveBoundaries on points is unfixable."""
        chain = [{
            "tool": "DissolveBoundaries",
            "params": {"inputLayer": {"url": POINT_URL}},
            "result_param": "dissolvedLayer",
        }]
        metadata = {POINT_URL: _make_metadata(_GEOM_POINT)}
        result = agent.validate_chain(chain, metadata, {})
        assert result["valid"] is False
        assert result.get("error") is not None

    def test_find_point_clusters_on_polygons_gives_error(self, agent):
        """FindPointClusters on polygons is unfixable."""
        chain = [{
            "tool": "FindPointClusters",
            "params": {"analysisLayer": {"url": POLYGON_URL}},
            "result_param": "pointClustersResultLayer",
        }]
        metadata = {POLYGON_URL: _make_metadata(_GEOM_POLYGON)}
        result = agent.validate_chain(chain, metadata, {})
        assert result["valid"] is False
        assert result.get("error") is not None

    def test_chain_tracks_previous_output_geometry(self, agent):
        """Buffer produces polygons, so OverlayLayers after it should be valid."""
        chain = [
            {
                "tool": "CreateBuffers",
                "params": {"inputLayer": {"url": POINT_URL}},
                "result_param": "bufferLayer",
            },
            {
                "tool": "OverlayLayers",
                "params": {
                    "inputLayer": {"url": "https://example.com/FeatureServer/3"},
                    "overlayLayer": "$PREVIOUS_RESULT",
                    "overlayType": "Intersect",
                },
                "result_param": "outputLayer",
            },
        ]
        metadata = {
            POINT_URL: _make_metadata(_GEOM_POINT),
            "https://example.com/FeatureServer/3": _make_metadata(_GEOM_POINT),
        }
        result = agent.validate_chain(chain, metadata, {})
        # Buffer output = polygon, so overlay(point, polygon) is fine
        assert result["valid"] is True

    def test_empty_chain_is_valid(self, agent):
        result = agent.validate_chain([], {}, {})
        assert result["valid"] is True

    def test_create_drive_time_on_polygon_gives_error(self, agent):
        """CreateDriveTimeAreas requires points."""
        chain = [{
            "tool": "CreateDriveTimeAreas",
            "params": {"inputLayer": {"url": POLYGON_URL}},
            "result_param": "driveTimeAreasLayer",
        }]
        metadata = {POLYGON_URL: _make_metadata(_GEOM_POLYGON)}
        result = agent.validate_chain(chain, metadata, {})
        assert result["valid"] is False


# ---------------------------------------------------------------------------
# _build_geometry_lookup / _resolve_layer_geometry
# ---------------------------------------------------------------------------

class TestGeometryHelpers:
    def test_build_lookup_from_metadata(self):
        metadata = {
            POINT_URL: _make_metadata(_GEOM_POINT),
            POLYGON_URL: _make_metadata(_GEOM_POLYGON),
        }
        lookup = _build_geometry_lookup(metadata, {})
        assert lookup[POINT_URL] == _GEOM_POINT
        assert lookup[POLYGON_URL] == _GEOM_POLYGON

    def test_build_lookup_from_geo_data(self):
        geo_data = {
            "service_url": POINT_URL,
            "metadata": {"geometry_type": _GEOM_POINT},
        }
        lookup = _build_geometry_lookup({}, geo_data)
        assert lookup[POINT_URL] == _GEOM_POINT

    def test_resolve_layer_url(self):
        lookup = {POINT_URL: _GEOM_POINT}
        result = _resolve_layer_geometry({"url": POINT_URL}, lookup, None)
        assert result == _GEOM_POINT

    def test_resolve_previous_result(self):
        result = _resolve_layer_geometry("$PREVIOUS_RESULT", {}, _GEOM_POLYGON)
        assert result == _GEOM_POLYGON

    def test_resolve_unknown_url(self):
        result = _resolve_layer_geometry({"url": "https://unknown.com/0"}, {}, None)
        assert result is None


# ---------------------------------------------------------------------------
# _TOOL_RESULT_PARAM — Completeness
# ---------------------------------------------------------------------------

class TestToolResultParam:
    """Ensure all tools in the catalog have a result param mapping."""

    EXPECTED_TOOLS = {
        "CreateBuffers", "CreateDriveTimeAreas", "FindNearest",
        "SummarizeNearby", "OverlayLayers", "SummarizeWithin",
        "JoinFeatures", "DissolveBoundaries", "FindHotSpots",
        "FindPointClusters", "CalculateDensity", "AggregatePoints",
        "EnrichLayer",
    }

    def test_all_tools_have_result_param(self):
        assert set(_TOOL_RESULT_PARAM.keys()) == self.EXPECTED_TOOLS


# ---------------------------------------------------------------------------
# _PARAM_VALUE_FIXES — shapeType normalization
# ---------------------------------------------------------------------------

class TestParamValueFixes:
    def test_fishnet_hexagon_normalized(self):
        assert _PARAM_VALUE_FIXES[("shapeType", "FishnetHexagon")] == "Hexagon"

    def test_fishnet_square_normalized(self):
        assert _PARAM_VALUE_FIXES[("shapeType", "FishnetSquare")] == "Fishnet"

    def test_lowercase_normalized(self):
        assert _PARAM_VALUE_FIXES[("shapeType", "hexagon")] == "Hexagon"


# ---------------------------------------------------------------------------
# _humanize_gp_error
# ---------------------------------------------------------------------------

class TestHumanizeGpError:
    def test_extracts_message_from_json(self, agent):
        raw = '{"messageCode": "AO_1536", "message": "Minimum of 60 points required."}'
        result = agent._humanize_gp_error(raw)
        assert result == "Minimum of 60 points required."

    def test_handles_multiple_json_fragments(self, agent):
        raw = (
            '{"messageCode": "AO_1536", "message": "Minimum of 60 points."}; '
            '{"messageCode": "AO_100007", "message": "FindHotSpots failed."}; '
            'Failed to execute (FindHotSpots).; Failed.'
        )
        result = agent._humanize_gp_error(raw)
        assert "Minimum of 60 points." in result
        assert "FindHotSpots failed." in result
        assert "Failed to execute (FindHotSpots)." in result
        assert "Failed." not in result  # Stripped generic "Failed."

    def test_plain_text_passthrough(self, agent):
        raw = "Something went wrong"
        result = agent._humanize_gp_error(raw)
        assert result == "Something went wrong"

    def test_empty_string(self, agent):
        result = agent._humanize_gp_error("")
        assert result == ""
