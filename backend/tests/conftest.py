"""Pytest configuration and shared fixtures for A2A architecture tests."""

import pytest
from unittest.mock import AsyncMock, MagicMock
from typing import Any


# ==================== Mock LLM Responses ====================

MOCK_PLANNER_RESPONSE_QUERY = """{
    "intent": "query",
    "agents": ["executor", "visualizer"],
    "parameters": {
        "layer_type": "terremotos",
        "filters": {"magnitude": ">5"},
        "location": null
    },
    "reasoning": "User wants to see earthquakes with magnitude above 5"
}"""

MOCK_PLANNER_RESPONSE_GREETING = """{
    "intent": "greeting",
    "agents": [],
    "parameters": {},
    "response": "¡Hola! ¿En qué puedo ayudarte hoy?"
}"""

MOCK_PLANNER_RESPONSE_VISUALIZE = """{
    "intent": "visualize",
    "agents": ["visualizer"],
    "parameters": {
        "layer_type": "cities",
        "visualize_by": "category"
    },
    "reasoning": "User wants to visualize cities by category"
}"""

MOCK_EXECUTOR_RESPONSE = """{
    "where_clause": "magnitude > 5",
    "order_by_fields": "magnitude DESC",
    "result_record_count": 100,
    "out_fields": "*",
    "reasoning": "Filtering earthquakes by magnitude greater than 5"
}"""

MOCK_VISUALIZER_RESPONSE = """{
    "renderer": {
        "type": "class-breaks",
        "field": "magnitude",
        "class_breaks": [
            {"min": 0, "max": 3, "size": 6, "color": [0, 255, 0, 1], "label": "Menor"},
            {"min": 3, "max": 5, "size": 10, "color": [255, 255, 0, 1], "label": "Moderado"},
            {"min": 5, "max": 10, "size": 16, "color": [255, 0, 0, 1], "label": "Severo"}
        ]
    },
    "cluster": {"enabled": false},
    "camera": {"zoom": 5, "tilt": 45, "duration": 2000},
    "popup": {"title_field": "place", "content_fields": ["magnitude", "depth", "time"]},
    "elevation_info": {"mode": "on-the-ground"},
    "insight": "Los terremotos más fuertes se concentran en el Cinturón de Fuego.",
    "reasoning": "Using class-breaks to show earthquake severity by magnitude"
}"""


# ==================== Mock LLM Provider ====================

class MockLLMProvider:
    """Mock LLM provider for testing A2A agents.

    Mirrors the LLMProvider interface (base.py) including
    response_format support, token tracking, and JSON mode.
    """

    def __init__(self, response_text: str = ""):
        self.response_text = response_text
        self._call_count = 0
        self._call_history: list[Any] = []
        # Mirror LLMProvider tracking attributes
        from app.services.llm.base import LLMUsage
        self.last_usage = LLMUsage()
        self.total_usage = LLMUsage()

    async def chat(
        self,
        messages: list[dict[str, str]],
        system_prompt: str | None = None,
        **kwargs: Any,
    ) -> str:
        """Mock chat method (accepts response_format, etc. via kwargs)."""
        self._call_count += 1
        self._call_history.append({
            "messages": messages,
            "system_prompt": system_prompt,
            "kwargs": kwargs,
        })
        return self.response_text

    async def structured_output(
        self,
        messages: list[dict[str, str]],
        system_prompt: str | None = None,
        schema_hint: str | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Mock structured output method (uses response_format internally)."""
        import json
        self._call_count += 1
        self._call_history.append({
            "messages": messages,
            "system_prompt": system_prompt,
            "schema_hint": schema_hint,
        })
        try:
            return json.loads(self.response_text)
        except json.JSONDecodeError:
            return {}

    def format_messages(
        self, messages: list[dict[str, str]], system_prompt: str | None = None
    ) -> list[dict[str, str]]:
        """Format messages with optional system prompt."""
        formatted = []
        if system_prompt:
            formatted.append({"role": "system", "content": system_prompt})
        formatted.extend(messages)
        return formatted

    def set_response(self, text: str) -> None:
        """Set the response text for next calls."""
        self.response_text = text

    @property
    def call_count(self) -> int:
        """Number of times the LLM was called."""
        return self._call_count

    @property
    def call_history(self) -> list:
        """History of all LLM calls."""
        return self._call_history


@pytest.fixture
def mock_llm():
    """Create a mock LLM provider."""
    return MockLLMProvider()


@pytest.fixture
def mock_llm_planner_query():
    """Mock LLM for planner with query intent."""
    return MockLLMProvider(MOCK_PLANNER_RESPONSE_QUERY)


@pytest.fixture
def mock_llm_planner_greeting():
    """Mock LLM for planner with greeting intent."""
    return MockLLMProvider(MOCK_PLANNER_RESPONSE_GREETING)


@pytest.fixture
def mock_llm_executor():
    """Mock LLM for executor query decisions."""
    return MockLLMProvider(MOCK_EXECUTOR_RESPONSE)


@pytest.fixture
def mock_llm_visualizer():
    """Mock LLM for visualizer symbology decisions."""
    return MockLLMProvider(MOCK_VISUALIZER_RESPONSE)


# ==================== Mock ArcGIS Client ====================

@pytest.fixture
def mock_arcgis_client():
    """Create a mock ArcGIS client."""
    client = MagicMock()

    # Mock metadata response
    client.get_service_metadata = AsyncMock(return_value={
        "name": "Earthquakes",
        "objectIdField": "OBJECTID",
        "displayField": "place",
        "geometryType": "esriGeometryPoint",
        "hasZ": False,
        "fields": [
            {"name": "OBJECTID", "type": "esriFieldTypeOID", "alias": "Object ID"},
            {"name": "magnitude", "type": "esriFieldTypeDouble", "alias": "Magnitude"},
            {"name": "depth", "type": "esriFieldTypeDouble", "alias": "Depth (km)"},
            {"name": "place", "type": "esriFieldTypeString", "alias": "Location"},
            {"name": "time", "type": "esriFieldTypeDate", "alias": "Time"},
        ],
        "maxRecordCount": 1000,
    })

    # Mock query response
    client.query_feature_service = AsyncMock(return_value={
        "features": [
            {
                "attributes": {
                    "OBJECTID": 1,
                    "magnitude": 5.5,
                    "depth": 10,
                    "place": "Chile",
                    "time": 1234567890000
                },
                "geometry": {"x": -70.5, "y": -33.4}
            },
            {
                "attributes": {
                    "OBJECTID": 2,
                    "magnitude": 6.2,
                    "depth": 15,
                    "place": "Japan",
                    "time": 1234567890001
                },
                "geometry": {"x": 139.7, "y": 35.7}
            }
        ]
    })

    # Mock distinct values
    client.get_distinct_values = AsyncMock(return_value=["Chile", "Japan", "USA", "Indonesia"])

    # Mock feature count
    client.get_feature_count = AsyncMock(return_value=100)

    # Mock aggregate statistics
    client.aggregate_statistics = AsyncMock(return_value={
        "features": [{
            "attributes": {
                "magnitude_min": 0.5,
                "magnitude_max": 9.1,
                "depth_min": 0,
                "depth_max": 700
            }
        }]
    })

    # Mock format fields for LLM
    client.format_fields_for_llm = MagicMock(return_value="""
## Campos disponibles:
- OBJECTID (OID): Object ID
- magnitude (Double): Magnitude
- depth (Double): Depth (km)
- place (String): Location
- time (Date): Time
""")

    return client


# ==================== Mock Session Facade ====================

@pytest.fixture
def mock_session_facade():
    """Create a mock session facade."""
    facade = MagicMock()

    # Mock token management
    facade.get_valid_token = AsyncMock(return_value="mock-token-12345")
    facade.is_authenticated = MagicMock(return_value=True)

    # Mock dynamic registry
    mock_registry = MagicMock()
    mock_registry.get_service_config = MagicMock(return_value=MagicMock(
        name="Earthquakes",
        url="https://services.arcgis.com/mock/FeatureServer/0",
        requires_auth=False,
    ))
    mock_registry.is_empty = MagicMock(return_value=False)
    # Use real ServiceConfig mocks with proper name attribute
    mock_service_config = MagicMock()
    mock_service_config.name = "Earthquakes"
    mock_registry.services = {"terremotos": mock_service_config}
    facade.get_dynamic_registry = MagicMock(return_value=mock_registry)

    # Mock context
    facade.get_context_for_agents = MagicMock(return_value={
        "conversation_history": "",
        "map_context": "",
        "selected_layer": None,
        "selected_layer_info": "",
        "available_services": "terremotos, ciudades",
    })

    return facade


# ==================== Sample A2A Memory ====================

@pytest.fixture
def sample_shared_memory():
    """Create a sample SharedMemory instance."""
    from app.a2a.memory import SharedMemory
    return SharedMemory(session_id="test-session-123")


@pytest.fixture
def sample_geo_data():
    """Create sample geo_data returned by executor.

    Note: Features do NOT include geometry - FeatureLayer connects directly to ArcGIS
    and handles geometry rendering. Camera positioning uses extent from ArcGIS response.
    """
    return {
        "features": [
            {
                "id": 1,
                "name": "Chile",
                "attributes": {"OBJECTID": 1, "magnitude": 5.5, "depth": 10, "place": "Chile"},
            },
            {
                "id": 2,
                "name": "Japan",
                "attributes": {"OBJECTID": 2, "magnitude": 6.2, "depth": 15, "place": "Japan"},
            }
        ],
        "count": 2,
        "total_count": 100,
        "service": "Earthquakes",
        "service_url": "https://services.arcgis.com/mock/FeatureServer/0",
        "definition_expression": "magnitude > 5",
        "layer_type": "terremotos",
        "display_field": "place",
        "field_aliases": {"magnitude": "Magnitude", "depth": "Depth (km)", "place": "Location"},
        "metadata": {
            "geometry_type": "esriGeometryPoint",
            "numeric_fields": ["magnitude", "depth"],
            "string_fields": ["place"],
            "date_fields": ["time"],
        },
        "field_statistics": {
            "magnitude": {"min": 0.5, "max": 9.1},
            "depth": {"min": 0, "max": 700},
        },
        "categorical_field_values": {"place": ["Chile", "Japan", "USA"]},
        "pagination": {"offset": 0, "limit": 100, "returned": 2, "total": 100, "hasMore": True},
        # Extent from ArcGIS response for camera positioning
        "extent": {
            "xmin": -70.5,
            "ymin": -33.4,
            "xmax": 139.7,
            "ymax": 35.7,
            "spatialReference": {"wkid": 4326}
        },
    }
