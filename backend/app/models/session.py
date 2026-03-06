"""Session state models for conversation history and map state.

All dataclasses include to_dict / from_dict for JSON serialisation to Redis.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass
class ConversationMessage:
    """A single message in the conversation history."""

    role: str  # "user" | "assistant"
    content: str
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    intent: str | None = None  # "query", "visualize", "analyze", etc.
    layer_affected: str | None = None  # Layer ID if this action affected a layer

    def to_dict(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "content": self.content,
            "timestamp": self.timestamp.isoformat(),
            "intent": self.intent,
            "layer_affected": self.layer_affected,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ConversationMessage":
        return cls(
            role=d["role"],
            content=d["content"],
            timestamp=datetime.fromisoformat(d["timestamp"]) if d.get("timestamp") else datetime.now(timezone.utc),
            intent=d.get("intent"),
            layer_affected=d.get("layer_affected"),
        )


@dataclass
class ActiveLayerState:
    """State of an active layer in the map."""

    layer_id: str
    layer_title: str
    service_url: str
    definition_expression: str = "1=1"  # Current filter
    renderer_type: str | None = None  # "simple", "class-breaks", "unique-value"
    visible: bool = True
    is_selected: bool = False  # Is this the currently focused layer?
    added_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict[str, Any]:
        return {
            "layer_id": self.layer_id,
            "layer_title": self.layer_title,
            "service_url": self.service_url,
            "definition_expression": self.definition_expression,
            "renderer_type": self.renderer_type,
            "visible": self.visible,
            "is_selected": self.is_selected,
            "added_at": self.added_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ActiveLayerState":
        return cls(
            layer_id=d["layer_id"],
            layer_title=d.get("layer_title", "Unknown"),
            service_url=d.get("service_url", ""),
            definition_expression=d.get("definition_expression", "1=1"),
            renderer_type=d.get("renderer_type"),
            visible=d.get("visible", True),
            is_selected=d.get("is_selected", False),
            added_at=datetime.fromisoformat(d["added_at"]) if d.get("added_at") else datetime.now(timezone.utc),
        )


@dataclass
class MapViewState:
    """Current state of the map view/camera."""

    center: tuple[float, float] = (0.0, 0.0)  # (longitude, latitude)
    zoom: float = 3.0
    tilt: float = 0.0
    heading: float = 0.0
    extent: dict[str, float] | None = None  # {xmin, ymin, xmax, ymax}

    def to_dict(self) -> dict[str, Any]:
        return {
            "center": list(self.center),
            "zoom": self.zoom,
            "tilt": self.tilt,
            "heading": self.heading,
            "extent": self.extent,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "MapViewState":
        center = d.get("center", [0.0, 0.0])
        return cls(
            center=(center[0], center[1]) if center else (0.0, 0.0),
            zoom=d.get("zoom", 3.0),
            tilt=d.get("tilt", 0.0),
            heading=d.get("heading", 0.0),
            extent=d.get("extent"),
        )


@dataclass
class QueryResultSummary:
    """Summary of the last query result for context."""

    layer_type: str
    feature_count: int
    definition_expression: str
    field_statistics: dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict[str, Any]:
        return {
            "layer_type": self.layer_type,
            "feature_count": self.feature_count,
            "definition_expression": self.definition_expression,
            "field_statistics": self.field_statistics,
            "timestamp": self.timestamp.isoformat(),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "QueryResultSummary":
        return cls(
            layer_type=d.get("layer_type", ""),
            feature_count=d.get("feature_count", 0),
            definition_expression=d.get("definition_expression", "1=1"),
            field_statistics=d.get("field_statistics", {}),
            timestamp=datetime.fromisoformat(d["timestamp"]) if d.get("timestamp") else datetime.now(timezone.utc),
        )


@dataclass
class SessionState:
    """Complete session state including conversation and map context."""

    session_id: str

    # Conversation history (maintain last N messages for context)
    conversation_history: list[ConversationMessage] = field(default_factory=list)
    max_history_size: int = 12  # 6 user + 6 assistant turns for multi-turn context

    # Active layers in the map
    active_layers: dict[str, ActiveLayerState] = field(default_factory=dict)
    selected_layer_id: str | None = None

    # Map view state
    map_view: MapViewState = field(default_factory=MapViewState)

    # Last query/visualization for context
    last_query_result: QueryResultSummary | None = None
    last_visualization: dict[str, Any] | None = None

    # Session metadata
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    last_activity: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def add_message(
        self,
        role: str,
        content: str,
        intent: str | None = None,
        layer_affected: str | None = None,
    ) -> None:
        """Add a message to conversation history, maintaining size limit.

        Args:
            role: "user" or "assistant"
            content: Message content
            intent: Optional intent classification
            layer_affected: Optional layer ID affected by this message
        """
        message = ConversationMessage(
            role=role,
            content=content,
            intent=intent,
            layer_affected=layer_affected,
        )
        self.conversation_history.append(message)

        # Trim to max size, keeping pairs (user, assistant) together
        while len(self.conversation_history) > self.max_history_size:
            self.conversation_history.pop(0)

        self.last_activity = datetime.now(timezone.utc)

    def get_conversation_context(self) -> str:
        """Format conversation history for LLM context.

        Returns:
            Formatted string of recent conversation
        """
        if not self.conversation_history:
            return "Sin conversación previa."

        lines = ["**Historial de conversación reciente:**\n"]

        for msg in self.conversation_history:
            role_label = "Usuario" if msg.role == "user" else "Asistente"
            # Truncate long messages
            content = msg.content[:200] + "..." if len(msg.content) > 200 else msg.content
            lines.append(f"- **{role_label}**: {content}")

            if msg.layer_affected:
                lines.append(f"  _(Capa afectada: {msg.layer_affected})_")

        return "\n".join(lines)

    def get_map_context(self) -> str:
        """Format current map state for LLM context.

        Returns:
            Formatted string describing map state
        """
        lines = ["**Estado actual del mapa:**\n"]

        # Map view
        lon, lat = self.map_view.center
        lines.append(f"- Centro: ({lon:.4f}, {lat:.4f}), Zoom: {self.map_view.zoom:.1f}")

        # Active layers
        if self.active_layers:
            lines.append(f"\n**Capas activas ({len(self.active_layers)}):**")
            for layer_id, layer in self.active_layers.items():
                selected_marker = " ← SELECCIONADA" if layer_id == self.selected_layer_id else ""
                lines.append(f"- **{layer.layer_title}**{selected_marker}")
                if layer.definition_expression != "1=1":
                    lines.append(f"  - Filtro: `{layer.definition_expression}`")
                if layer.renderer_type:
                    lines.append(f"  - Renderer: {layer.renderer_type}")
        else:
            lines.append("\nNo hay capas activas en el mapa.")

        return "\n".join(lines)

    def get_selected_layer(self) -> ActiveLayerState | None:
        """Get the currently selected layer state."""
        if not self.selected_layer_id:
            return None
        return self.active_layers.get(self.selected_layer_id)

    def get_selected_layer_info(self) -> str:
        """Format selected layer info for LLM context.

        Returns:
            Formatted string describing the selected layer
        """
        layer = self.get_selected_layer()
        if not layer:
            return "No hay capa seleccionada actualmente."

        lines = [f"**Capa seleccionada: {layer.layer_title}**\n"]
        lines.append(f"- URL: {layer.service_url}")
        lines.append(f"- Filtro actual: `{layer.definition_expression}`")

        if layer.renderer_type:
            lines.append(f"- Tipo de simbología: {layer.renderer_type}")

        lines.append(
            "\nSi el usuario dice 'esa capa', 'los datos actuales', 'filtra más', etc., "
            "se refiere a esta capa."
        )

        return "\n".join(lines)

    def update_layer(
        self,
        layer_id: str,
        **updates: Any,
    ) -> None:
        """Update or create a layer's state.

        Args:
            layer_id: Layer identifier
            **updates: Fields to update (layer_title, service_url, etc.)
        """
        if layer_id in self.active_layers:
            layer = self.active_layers[layer_id]
            for key, value in updates.items():
                if hasattr(layer, key):
                    setattr(layer, key, value)
        else:
            # Create new layer entry
            self.active_layers[layer_id] = ActiveLayerState(
                layer_id=layer_id,
                layer_title=updates.get("layer_title", "Unknown"),
                service_url=updates.get("service_url", ""),
                definition_expression=updates.get("definition_expression", "1=1"),
                renderer_type=updates.get("renderer_type"),
                visible=updates.get("visible", True),
            )

        self.last_activity = datetime.now(timezone.utc)

    def set_selected_layer(self, layer_id: str | None) -> None:
        """Set the currently selected/focused layer.

        Args:
            layer_id: Layer ID to select, or None to deselect
        """
        # Deselect previous
        if self.selected_layer_id and self.selected_layer_id in self.active_layers:
            self.active_layers[self.selected_layer_id].is_selected = False

        # Select new
        self.selected_layer_id = layer_id
        if layer_id and layer_id in self.active_layers:
            self.active_layers[layer_id].is_selected = True

        self.last_activity = datetime.now(timezone.utc)

    def remove_layer(self, layer_id: str) -> None:
        """Remove a layer from active layers.

        Args:
            layer_id: Layer ID to remove
        """
        if layer_id in self.active_layers:
            del self.active_layers[layer_id]

        if self.selected_layer_id == layer_id:
            self.selected_layer_id = None

        self.last_activity = datetime.now(timezone.utc)

    def update_map_view(
        self,
        center: tuple[float, float] | None = None,
        zoom: float | None = None,
        tilt: float | None = None,
        heading: float | None = None,
        extent: dict[str, float] | None = None,
    ) -> None:
        """Update the map view state.

        Args:
            center: (longitude, latitude) tuple
            zoom: Zoom level
            tilt: Camera tilt
            heading: Camera heading
            extent: Map extent bounds
        """
        if center is not None:
            self.map_view.center = center
        if zoom is not None:
            self.map_view.zoom = zoom
        if tilt is not None:
            self.map_view.tilt = tilt
        if heading is not None:
            self.map_view.heading = heading
        if extent is not None:
            self.map_view.extent = extent

        self.last_activity = datetime.now(timezone.utc)

    def store_query_result(
        self,
        layer_type: str,
        feature_count: int,
        definition_expression: str,
        field_statistics: dict[str, Any] | None = None,
    ) -> None:
        """Store summary of the last query result.

        Args:
            layer_type: Type of layer queried
            feature_count: Number of features returned
            definition_expression: SQL filter used
            field_statistics: Optional field statistics
        """
        self.last_query_result = QueryResultSummary(
            layer_type=layer_type,
            feature_count=feature_count,
            definition_expression=definition_expression,
            field_statistics=field_statistics or {},
        )
        self.last_activity = datetime.now(timezone.utc)

    def clear(self) -> None:
        """Clear all session state except session_id."""
        self.conversation_history.clear()
        self.active_layers.clear()
        self.selected_layer_id = None
        self.map_view = MapViewState()
        self.last_query_result = None
        self.last_visualization = None
        self.last_activity = datetime.now(timezone.utc)

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "conversation_history": [m.to_dict() for m in self.conversation_history],
            "max_history_size": self.max_history_size,
            "active_layers": {k: v.to_dict() for k, v in self.active_layers.items()},
            "selected_layer_id": self.selected_layer_id,
            "map_view": self.map_view.to_dict(),
            "last_query_result": self.last_query_result.to_dict() if self.last_query_result else None,
            "last_visualization": self.last_visualization,
            "created_at": self.created_at.isoformat(),
            "last_activity": self.last_activity.isoformat(),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "SessionState":
        s = cls(session_id=d["session_id"])
        s.conversation_history = [
            ConversationMessage.from_dict(m) for m in d.get("conversation_history", [])
        ]
        s.max_history_size = d.get("max_history_size", 12)
        s.active_layers = {
            k: ActiveLayerState.from_dict(v) for k, v in d.get("active_layers", {}).items()
        }
        s.selected_layer_id = d.get("selected_layer_id")
        s.map_view = MapViewState.from_dict(d["map_view"]) if d.get("map_view") else MapViewState()
        s.last_query_result = (
            QueryResultSummary.from_dict(d["last_query_result"])
            if d.get("last_query_result") else None
        )
        s.last_visualization = d.get("last_visualization")
        s.created_at = datetime.fromisoformat(d["created_at"]) if d.get("created_at") else datetime.now(timezone.utc)
        s.last_activity = datetime.fromisoformat(d["last_activity"]) if d.get("last_activity") else datetime.now(timezone.utc)
        return s
