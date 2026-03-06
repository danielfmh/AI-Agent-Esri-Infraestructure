"""Pydantic models for API requests and responses."""

from typing import Any, Literal

from pydantic import BaseModel, Field


class AgentMessage(BaseModel):
    """Message from user to agent."""

    message: str = Field(..., description="User's message text")
    session_id: str = Field(..., description="Session identifier")
    arcgis_token: str | None = Field(None, description="ArcGIS access token")


class CameraAction(BaseModel):
    """Camera movement action for the map."""

    type: Literal["goto", "rotate", "zoom"] = "goto"
    target: dict[str, Any] = Field(
        default_factory=dict,
        description="Target position (center, zoom, heading, tilt)",
    )
    duration: int = Field(2000, description="Animation duration in milliseconds")


class MarkerConfig(BaseModel):
    """Configuration for a map marker/callout."""

    id: str = Field(..., description="Unique marker identifier")
    type: Literal["person", "incident", "alert", "info"] = "info"
    position: dict[str, float] = Field(
        ..., description="Geographic position (longitude, latitude, z)"
    )
    title: str = Field("", description="Marker title")
    description: str = Field("", description="Marker description")
    icon: str | None = Field(None, description="Icon URL or name")
    color: str = Field("#00C8FF", description="Marker color (hex)")
    show_callout: bool = Field(True, description="Show callout line")


class SymbologyConfig(BaseModel):
    """Symbology configuration for a layer."""

    layer_id: str = Field(..., description="Layer identifier")
    renderer_type: Literal["simple", "unique-value", "class-breaks"] = "simple"
    symbol: dict[str, Any] = Field(default_factory=dict, description="Symbol definition")
    field: str | None = Field(None, description="Field for classification")
    classes: list[dict[str, Any]] = Field(
        default_factory=list, description="Classification breaks or values"
    )


class VisualizationConfig(BaseModel):
    """Complete visualization configuration."""

    camera: CameraAction | None = None
    markers: list[MarkerConfig] = Field(default_factory=list)
    symbology: list[SymbologyConfig] = Field(default_factory=list)
    highlight_ids: list[str] = Field(
        default_factory=list, description="Feature IDs to highlight"
    )
    clear_previous: bool = Field(True, description="Clear previous visualizations")


class AgentAction(BaseModel):
    """Action to be executed by the frontend."""

    type: Literal[
        "camera_move",
        "add_marker",
        "remove_marker",
        "highlight",
        "clear_highlight",
        "set_symbology",
        "show_stats",
        "play_audio",
    ]
    payload: dict[str, Any] = Field(default_factory=dict)


class AgentResponse(BaseModel):
    """Response from agent to frontend."""

    type: Literal["narration", "action", "data", "visualization", "error", "complete"]
    payload: dict[str, Any] = Field(default_factory=dict)
    timestamp: float | None = None


class GeoFeature(BaseModel):
    """Geographic feature from ArcGIS."""

    id: str | int
    geometry: dict[str, Any]
    attributes: dict[str, Any]


class QueryResult(BaseModel):
    """Result of an ArcGIS query."""

    features: list[GeoFeature] = Field(default_factory=list)
    count: int = 0
    exceeded_limit: bool = False
    fields: list[dict[str, str]] = Field(default_factory=list)
