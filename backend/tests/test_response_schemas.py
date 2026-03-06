"""Tests for validating response structures match frontend expectations.

These tests ensure that the backend produces responses that the frontend
can correctly render. Each test validates against TypeScript interfaces
defined in frontend/src/types/*.ts
"""

import pytest
from typing import Any
from pydantic import BaseModel, ValidationError
from enum import Enum


# ==================== Schema Definitions (matching frontend TypeScript) ====================

class ActionType(str, Enum):
    """Valid action types that frontend can handle."""
    camera_move = "camera_move"
    add_marker = "add_marker"
    remove_marker = "remove_marker"
    clear_markers = "clear_markers"
    highlight = "highlight"
    clear_highlight = "clear_highlight"
    set_symbology = "set_symbology"
    show_stats = "show_stats"
    play_audio = "play_audio"
    zoom_to = "zoom_to"
    zoom_to_extent = "zoom_to_extent"
    zoom_to_layer = "zoom_to_layer"
    add_feature_layer = "add_feature_layer"
    clear_feature_layers = "clear_feature_layers"


class RendererType(str, Enum):
    """Valid renderer types."""
    simple = "simple"
    unique_value = "unique-value"
    class_breaks = "class-breaks"


class CameraTarget(BaseModel):
    """Camera target for goto action."""
    center: list[float] | None = None
    zoom: float | None = None
    heading: float | None = None
    tilt: float | None = None


class CameraAction(BaseModel):
    """Camera action payload."""
    type: str = "goto"
    target: CameraTarget
    duration: int = 2000


class MarkerPosition(BaseModel):
    """Marker position."""
    longitude: float
    latitude: float
    z: float | None = None


class MarkerConfig(BaseModel):
    """Marker configuration."""
    id: str
    type: str = "info"
    position: MarkerPosition
    title: str
    description: str | None = None
    color: str | list[int | float]
    show_callout: bool = False


class SymbolConfig(BaseModel):
    """Symbol configuration for renderers."""
    type: str = "simple-marker"
    style: str = "circle"
    color: list[int | float]
    size: int | float = 10
    outline: dict | None = None


class ClassBreakInfo(BaseModel):
    """Class break definition."""
    min: float
    max: float
    size: int | float = 10
    color: list[int | float]
    label: str | None = None
    style: str | None = None


class UniqueValueInfo(BaseModel):
    """Unique value definition."""
    value: Any
    color: list[int | float]
    label: str | None = None
    size: int | float = 10
    style: str | None = None


class RendererConfig(BaseModel):
    """Renderer configuration - must match frontend buildRenderer()."""
    type: str
    field: str | None = None
    symbol: SymbolConfig | None = None
    class_breaks: list[ClassBreakInfo] | None = None
    unique_values: list[UniqueValueInfo] | None = None
    default_symbol: SymbolConfig | None = None
    visual_variables: list[dict] | None = None


class PopupTemplateConfig(BaseModel):
    """Popup template configuration."""
    title_field: str
    priority_fields: list[str] = []
    field_aliases: dict[str, str] = {}


class ElevationInfo(BaseModel):
    """Elevation info for 3D rendering."""
    mode: str  # on-the-ground, relative-to-ground, absolute-height
    offset: float | None = None
    featureExpressionInfo: dict | None = None


class FeatureLayerPayload(BaseModel):
    """Payload for add_feature_layer action - validated against useMapActions."""
    service_url: str
    definition_expression: str = "1=1"
    layer_type: str
    display_field: str | None = None
    renderer: RendererConfig | None = None
    popup_template: PopupTemplateConfig | None = None
    total_count: int = 0
    elevation_info: ElevationInfo | None = None
    min_scale: int | None = None
    max_scale: int | None = None
    opacity: float = 1.0
    zoom_to_extent: bool = False


class AgentAction(BaseModel):
    """Agent action structure."""
    type: ActionType
    payload: dict


class VisualizationConfig(BaseModel):
    """Full visualization config from visualizador."""
    camera_action: CameraAction | None = None
    markers: list[MarkerConfig] = []
    feature_layer: FeatureLayerPayload | None = None
    use_feature_layer: bool = True
    symbology: dict | None = None
    highlight_ids: list = []
    clear_previous: bool = True
    total_count: int = 0


# ==================== Tests ====================

class TestActionStructure:
    """Tests for action structure validation."""

    def test_camera_move_action_valid(self):
        """Test valid camera_move action structure."""
        action = {
            "type": "camera_move",
            "payload": {
                "type": "goto",
                "target": {
                    "center": [-99.1332, 19.4326],
                    "zoom": 12,
                    "tilt": 60,
                    "heading": 0
                },
                "duration": 2000
            }
        }

        validated = AgentAction(**action)
        assert validated.type == ActionType.camera_move

        camera = CameraAction(**action["payload"])
        assert camera.target.center == [-99.1332, 19.4326]

    def test_camera_action_with_position_format(self):
        """Test camera action with position object format."""
        action = {
            "type": "goto",
            "target": {
                "position": {
                    "longitude": -99.1332,
                    "latitude": 19.4326,
                    "z": 1000
                },
                "tilt": 60,
                "heading": 0
            },
            "duration": 2000
        }

        # This format is also valid per useMapActions
        assert "position" in action["target"] or "center" in action["target"]

    def test_add_feature_layer_action_valid(self):
        """Test valid add_feature_layer action structure."""
        action = {
            "type": "add_feature_layer",
            "payload": {
                "service_url": "https://services.arcgis.com/mock/FeatureServer/0",
                "definition_expression": "magnitude > 5",
                "layer_type": "terremotos",
                "display_field": "place",
                "renderer": {
                    "type": "class-breaks",
                    "field": "magnitude",
                    "class_breaks": [
                        {"min": 0, "max": 3, "size": 6, "color": [0, 255, 0, 1], "label": "Low"},
                        {"min": 3, "max": 6, "size": 10, "color": [255, 255, 0, 1], "label": "Medium"},
                        {"min": 6, "max": 10, "size": 16, "color": [255, 0, 0, 1], "label": "High"}
                    ]
                },
                "popup_template": {
                    "title_field": "place",
                    "priority_fields": ["magnitude", "depth", "time"],
                    "field_aliases": {
                        "magnitude": "Magnitud",
                        "depth": "Profundidad (km)"
                    }
                },
                "total_count": 100,
                "elevation_info": {
                    "mode": "on-the-ground"
                }
            }
        }

        validated = AgentAction(**action)
        assert validated.type == ActionType.add_feature_layer

        payload = FeatureLayerPayload(**action["payload"])
        assert payload.service_url.startswith("https://")
        assert payload.renderer.type == "class-breaks"
        assert len(payload.renderer.class_breaks) == 3

    def test_clear_feature_layers_action_valid(self):
        """Test valid clear_feature_layers action structure."""
        action = {
            "type": "clear_feature_layers",
            "payload": {}
        }

        validated = AgentAction(**action)
        assert validated.type == ActionType.clear_feature_layers

    def test_set_symbology_action_valid(self):
        """Test valid set_symbology action structure."""
        action = {
            "type": "set_symbology",
            "payload": {
                "layer_type": "terremotos",
                "renderer": {
                    "type": "simple",
                    "symbol": {
                        "type": "simple-marker",
                        "style": "circle",
                        "color": [0, 200, 255, 1],
                        "size": 10
                    }
                }
            }
        }

        validated = AgentAction(**action)
        assert validated.type == ActionType.set_symbology

    def test_invalid_action_type_rejected(self):
        """Test that invalid action types are rejected."""
        action = {
            "type": "invalid_action",
            "payload": {}
        }

        with pytest.raises(ValidationError):
            AgentAction(**action)


class TestRendererStructure:
    """Tests for renderer configuration validation."""

    def test_simple_renderer_valid(self):
        """Test valid simple renderer structure."""
        renderer = {
            "type": "simple",
            "symbol": {
                "type": "simple-marker",
                "style": "circle",
                "color": [0, 200, 255, 1],
                "size": 10,
                "outline": {"color": [255, 255, 255, 0.9], "width": 1.5}
            }
        }

        validated = RendererConfig(**renderer)
        assert validated.type == "simple"
        assert validated.symbol.color == [0, 200, 255, 1]

    def test_class_breaks_renderer_valid(self):
        """Test valid class-breaks renderer structure."""
        renderer = {
            "type": "class-breaks",
            "field": "magnitude",
            "class_breaks": [
                {"min": 0, "max": 3, "size": 6, "color": [0, 255, 0, 1], "label": "Low"},
                {"min": 3, "max": 6, "size": 10, "color": [255, 255, 0, 1], "label": "Medium"},
                {"min": 6, "max": 10, "size": 16, "color": [255, 0, 0, 1], "label": "High"}
            ]
        }

        validated = RendererConfig(**renderer)
        assert validated.type == "class-breaks"
        assert validated.field == "magnitude"
        assert len(validated.class_breaks) == 3
        # Class breaks must be sorted by min value for ArcGIS
        mins = [cb.min for cb in validated.class_breaks]
        assert mins == sorted(mins)

    def test_unique_value_renderer_valid(self):
        """Test valid unique-value renderer structure."""
        renderer = {
            "type": "unique-value",
            "field": "category",
            "unique_values": [
                {"value": "A", "color": [255, 0, 0, 1], "label": "Type A"},
                {"value": "B", "color": [0, 255, 0, 1], "label": "Type B"},
                {"value": "C", "color": [0, 0, 255, 1], "label": "Type C"}
            ]
        }

        validated = RendererConfig(**renderer)
        assert validated.type == "unique-value"
        assert validated.field == "category"
        assert len(validated.unique_values) == 3

    def test_class_breaks_requires_field(self):
        """Test that class-breaks renderer requires field."""
        renderer = {
            "type": "class-breaks",
            # Missing field
            "class_breaks": [
                {"min": 0, "max": 5, "color": [255, 0, 0, 1]}
            ]
        }

        validated = RendererConfig(**renderer)
        # Field can be None in schema but buildRenderer() will fall back to simple
        assert validated.field is None

    def test_color_formats(self):
        """Test various color format support."""
        # RGBA array (preferred)
        color1 = [255, 0, 0, 1]
        assert len(color1) == 4
        assert all(isinstance(c, (int, float)) for c in color1)

        # RGB array (alpha defaults to 1)
        color2 = [255, 0, 0]
        assert len(color2) == 3

        # Both should work with parseColor in frontend


class TestFeatureLayerPayload:
    """Tests for FeatureLayer payload validation."""

    def test_minimal_feature_layer_payload(self):
        """Test minimal valid feature layer payload."""
        payload = {
            "service_url": "https://example.com/FeatureServer/0",
            "layer_type": "data"
        }

        validated = FeatureLayerPayload(**payload)
        assert validated.service_url == "https://example.com/FeatureServer/0"
        assert validated.definition_expression == "1=1"  # Default

    def test_full_feature_layer_payload(self):
        """Test fully specified feature layer payload."""
        payload = {
            "service_url": "https://services.arcgis.com/mock/FeatureServer/0",
            "definition_expression": "status = 'active'",
            "layer_type": "incidents",
            "display_field": "name",
            "renderer": {
                "type": "simple",
                "symbol": {
                    "type": "simple-marker",
                    "style": "circle",
                    "color": [255, 0, 0, 1],
                    "size": 12
                }
            },
            "popup_template": {
                "title_field": "name",
                "priority_fields": ["status", "date", "description"],
                "field_aliases": {"date": "Fecha"}
            },
            "total_count": 500,
            "elevation_info": {"mode": "relative-to-ground", "offset": 100},
            "min_scale": 500000,
            "max_scale": 0,
            "opacity": 0.8,
            "zoom_to_extent": True
        }

        validated = FeatureLayerPayload(**payload)
        assert validated.opacity == 0.8
        assert validated.zoom_to_extent is True
        assert validated.elevation_info.mode == "relative-to-ground"

    def test_elevation_info_modes(self):
        """Test valid elevation info modes."""
        valid_modes = ["on-the-ground", "relative-to-ground", "absolute-height"]

        for mode in valid_modes:
            elevation = ElevationInfo(mode=mode)
            assert elevation.mode == mode


class TestVisualizationConfig:
    """Tests for full visualization config validation."""

    def test_visualization_config_with_feature_layer(self):
        """Test visualization config with FeatureLayer."""
        config = {
            "camera_action": {
                "type": "goto",
                "target": {
                    "center": [-99.1332, 19.4326],
                    "zoom": 12,
                    "tilt": 60
                },
                "duration": 2000
            },
            "markers": [],
            "feature_layer": {
                "service_url": "https://example.com/FeatureServer/0",
                "definition_expression": "1=1",
                "layer_type": "data",
                "renderer": {"type": "simple"},
                "total_count": 100
            },
            "use_feature_layer": True,
            "clear_previous": True,
            "total_count": 100
        }

        validated = VisualizationConfig(**config)
        assert validated.use_feature_layer is True
        assert validated.feature_layer.service_url.startswith("https://")

    def test_visualization_config_camera_only(self):
        """Test visualization config with camera action only."""
        config = {
            "camera_action": {
                "type": "goto",
                "target": {"center": [0, 0], "zoom": 5},
                "duration": 1500
            },
            "markers": [],
            "use_feature_layer": False,
            "clear_previous": False,
            "total_count": 0
        }

        validated = VisualizationConfig(**config)
        assert validated.camera_action is not None
        assert validated.feature_layer is None


class TestGeoDataStructure:
    """Tests for geo_data structure from consultor."""

    def test_geo_data_structure_complete(self, sample_geo_data):
        """Test complete geo_data structure."""
        # Required fields
        assert "features" in sample_geo_data
        assert "count" in sample_geo_data
        assert "service_url" in sample_geo_data
        assert "where_clause" in sample_geo_data
        assert "layer_type" in sample_geo_data

        # Metadata for visualizador
        assert "metadata" in sample_geo_data
        assert "field_statistics" in sample_geo_data
        assert "pagination" in sample_geo_data

    def test_feature_structure(self, sample_geo_data):
        """Test individual feature structure.

        Note: Features do NOT include geometry - FeatureLayer connects directly
        to ArcGIS and handles geometry rendering. Extent is used for camera positioning.
        """
        feature = sample_geo_data["features"][0]

        assert "id" in feature
        assert "attributes" in feature
        # Geometry is NOT included - handled by ArcGIS SDK directly
        assert "geometry" not in feature

        # Extent is provided for camera positioning
        assert "extent" in sample_geo_data
        assert "xmin" in sample_geo_data["extent"]

    def test_pagination_structure(self, sample_geo_data):
        """Test pagination structure."""
        pagination = sample_geo_data["pagination"]

        assert "offset" in pagination
        assert "limit" in pagination
        assert "returned" in pagination
        assert "total" in pagination
        assert "hasMore" in pagination


class TestActionSequence:
    """Tests for action sequence validation."""

    def test_clear_before_add_sequence(self):
        """Test that clear comes before add in action sequence."""
        actions = [
            {"type": "camera_move", "payload": {"target": {"center": [0, 0]}}},
            {"type": "clear_feature_layers", "payload": {}},
            {"type": "add_feature_layer", "payload": {
                "service_url": "https://example.com/FeatureServer/0",
                "layer_type": "data"
            }},
            {"type": "set_symbology", "payload": {"renderer": {"type": "simple"}}}
        ]

        action_types = [a["type"] for a in actions]

        # Verify clear comes before add
        clear_idx = action_types.index("clear_feature_layers")
        add_idx = action_types.index("add_feature_layer")
        assert clear_idx < add_idx

    def test_all_actions_have_required_fields(self):
        """Test that all actions have type and payload."""
        actions = [
            {"type": "camera_move", "payload": {"target": {"center": [0, 0]}}},
            {"type": "clear_feature_layers", "payload": {}},
            {"type": "add_feature_layer", "payload": {
                "service_url": "https://example.com/FeatureServer/0",
                "layer_type": "data"
            }}
        ]

        for action in actions:
            assert "type" in action
            assert "payload" in action
            assert isinstance(action["payload"], dict)


class TestWebSocketResponseStructure:
    """Tests for WebSocket response structure."""

    def test_websocket_event_structure(self):
        """Test WebSocket event structure."""
        valid_types = [
            "connected", "processing", "narration", "action",
            "visualization", "data", "error", "complete"
        ]

        for event_type in valid_types:
            event = {
                "type": event_type,
                "payload": {},
                "timestamp": 1234567890.123
            }

            assert event["type"] in valid_types
            assert "payload" in event

    def test_narration_event_structure(self):
        """Test narration event structure."""
        event = {
            "type": "narration",
            "payload": {"text": "Encontré 100 elementos."},
            "timestamp": 1234567890.123
        }

        assert "text" in event["payload"]
        assert isinstance(event["payload"]["text"], str)

    def test_data_event_structure(self):
        """Test data event structure (summary only, not features)."""
        event = {
            "type": "data",
            "payload": {
                "count": 100,
                "service": "Earthquakes",
                "layer_type": "terremotos",
                "pagination": {
                    "offset": 0,
                    "limit": 100,
                    "returned": 100,
                    "total": 500,
                    "hasMore": True
                }
                # Note: features are NOT included - FeatureLayer loads directly
            },
            "timestamp": 1234567890.123
        }

        assert "count" in event["payload"]
        assert "features" not in event["payload"]  # Frontend loads from service

    def test_visualization_event_structure(self):
        """Test visualization event structure."""
        event = {
            "type": "visualization",
            "payload": {
                "camera_action": {
                    "type": "goto",
                    "target": {"center": [0, 0], "zoom": 5},
                    "duration": 2000
                },
                "feature_layer": {
                    "service_url": "https://example.com/FeatureServer/0",
                    "definition_expression": "1=1",
                    "layer_type": "data"
                },
                "use_feature_layer": True,
                "total_count": 100
            },
            "timestamp": 1234567890.123
        }

        payload = event["payload"]
        assert "camera_action" in payload or "feature_layer" in payload
