"""Tests for app/a2a/graph.py — routing functions and helpers."""

import pytest

from app.a2a.graph import (
    route_after_planner,
    route_after_executor,
    _resolve_layer_type,
    _generate_narration,
)
from app.a2a.memory import SharedMemory, QueryResult


def _make_state(**overrides) -> dict:
    """Create a minimal PipelineState dict for routing tests."""
    base = {
        "user_message": "",
        "session_id": "test",
        "arcgis_token": "",
        "session_context": None,
        "plan": None,
        "intent": "",
        "parameters": {},
        "agents_to_run": [],
        "pipeline_data": {},
        "narration_text": "",
        "actions": [],
        "visualization_config": None,
        "geo_data": None,
        "confidence_data": None,
        "error": None,
        "clarification": None,
        "memory": None,
    }
    base.update(overrides)
    return base


class TestRouteAfterPlanner:
    def test_greeting_goes_to_done(self):
        state = _make_state(intent="greeting")
        assert route_after_planner(state) == "done"

    def test_help_goes_to_done(self):
        state = _make_state(intent="help")
        assert route_after_planner(state) == "done"

    def test_visualize_goes_to_visualizer_only(self):
        state = _make_state(intent="visualize")
        assert route_after_planner(state) == "visualizer_only"

    def test_query_and_visualize_goes_to_executor(self):
        state = _make_state(intent="query_and_visualize")
        assert route_after_planner(state) == "executor"

    def test_query_goes_to_executor(self):
        state = _make_state(intent="query")
        assert route_after_planner(state) == "executor"

    def test_clarification_goes_to_done(self):
        state = _make_state(clarification={"question": "What?"})
        assert route_after_planner(state) == "done"


class TestRouteAfterExecutor:
    def test_error_goes_to_finalize(self):
        state = _make_state(error="Something failed")
        assert route_after_executor(state) == "finalize"

    def test_skip_visualization_goes_to_finalize(self):
        state = _make_state(pipeline_data={"skip_visualization": True})
        assert route_after_executor(state) == "finalize"

    def test_query_only_without_visualizer_goes_to_finalize(self):
        state = _make_state(intent="query", agents_to_run=["executor"])
        assert route_after_executor(state) == "finalize"

    def test_normal_goes_to_visualizer(self):
        state = _make_state(intent="query_and_visualize", agents_to_run=["executor", "visualizer"])
        assert route_after_executor(state) == "visualizer"


class TestResolveLayerType:
    def test_generic_phrase_resolved(self):
        memory = SharedMemory(session_id="test")
        memory.last_query_result = QueryResult(
            layer_type="terremotos",
            feature_count=100,
            definition_expression="1=1",
            service_url="https://example.com/0",
        )
        params = {"layer_type": "usar capa actual"}
        result = _resolve_layer_type(params, memory)
        assert result["layer_type"] == "terremotos"

    def test_specific_layer_unchanged(self):
        memory = SharedMemory(session_id="test")
        params = {"layer_type": "hospitales"}
        result = _resolve_layer_type(params, memory)
        assert result["layer_type"] == "hospitales"

    def test_empty_layer_type(self):
        memory = SharedMemory(session_id="test")
        params = {"layer_type": ""}
        result = _resolve_layer_type(params, memory)
        assert result["layer_type"] == ""


class TestGenerateNarration:
    def test_no_geo_data(self):
        state = _make_state()
        assert _generate_narration(state) == "Solicitud procesada."

    def test_zero_count(self):
        state = _make_state(geo_data={"count": 0, "layer_type": "hospitales"})
        narration = _generate_narration(state)
        assert "No se encontraron" in narration
        assert "hospitales" in narration

    def test_one_element(self):
        state = _make_state(geo_data={"count": 1, "layer_type": "hospitales"})
        narration = _generate_narration(state)
        assert "1 elemento" in narration

    def test_multiple_elements(self):
        state = _make_state(geo_data={"count": 42, "layer_type": "terremotos"})
        narration = _generate_narration(state)
        assert "42" in narration
        assert "terremotos" in narration


class TestSpatialRouting:
    """Tests for spatial analysis routing paths."""

    def test_spatial_analysis_without_executor_goes_to_spatial(self):
        state = _make_state(
            intent="spatial_analysis",
            agents_to_run=["spatial_analyst", "visualizer"],
        )
        assert route_after_planner(state) == "spatial"

    def test_spatial_analysis_with_executor_goes_to_executor(self):
        state = _make_state(
            intent="spatial_analysis",
            agents_to_run=["executor", "spatial_analyst", "visualizer"],
        )
        assert route_after_planner(state) == "executor"

    def test_hotspot_analysis_goes_to_executor(self):
        state = _make_state(
            intent="hotspot_analysis",
            agents_to_run=["executor", "spatial_analyst", "visualizer"],
        )
        assert route_after_planner(state) == "executor"

    def test_executor_routes_to_spatial_for_spatial_intent(self):
        state = _make_state(
            intent="hotspot_analysis",
            agents_to_run=["executor", "spatial_analyst", "visualizer"],
        )
        assert route_after_executor(state) == "spatial"

    def test_executor_routes_to_spatial_for_proximity_intent(self):
        state = _make_state(
            intent="proximity",
            agents_to_run=["executor", "spatial_analyst", "visualizer"],
        )
        assert route_after_executor(state) == "spatial"

    def test_accessibility_without_executor_goes_to_spatial(self):
        state = _make_state(
            intent="accessibility",
            agents_to_run=["spatial_analyst", "visualizer"],
        )
        assert route_after_planner(state) == "spatial"
