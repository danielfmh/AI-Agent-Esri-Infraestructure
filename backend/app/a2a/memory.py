"""Shared Memory Store for A2A agents.

================================================================================
                            SHARED MEMORY
================================================================================

This module provides shared memory that agents can read and write, allowing
sharing of context and tracking decision history.

MemoryStore uses a local in-process cache during pipeline execution and
flushes to Redis at the end of each pipeline run (finalize_node).

PRINCIPLE: STATISTICS, NOT RAW DATA — DataSummaryForLLM, not 10,000+ features.
"""

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class FieldStats:
    """Statistics for a numeric field."""

    min: float
    max: float
    avg: float
    std: float | None = None
    count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {"min": self.min, "max": self.max, "avg": self.avg, "std": self.std, "count": self.count}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "FieldStats":
        return cls(min=d["min"], max=d["max"], avg=d["avg"], std=d.get("std"), count=d.get("count", 0))


@dataclass
class Extent:
    """Geographic extent."""

    xmin: float
    ymin: float
    xmax: float
    ymax: float
    spatial_reference: int = 4326

    @property
    def center(self) -> tuple[float, float]:
        return ((self.xmin + self.xmax) / 2, (self.ymin + self.ymax) / 2)

    @property
    def span(self) -> tuple[float, float]:
        return (self.xmax - self.xmin, self.ymax - self.ymin)

    def to_dict(self) -> dict[str, Any]:
        return {"xmin": self.xmin, "ymin": self.ymin, "xmax": self.xmax, "ymax": self.ymax, "spatial_reference": self.spatial_reference}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Extent":
        return cls(xmin=d["xmin"], ymin=d["ymin"], xmax=d["xmax"], ymax=d["ymax"], spatial_reference=d.get("spatial_reference", 4326))


@dataclass
class FieldInfo:
    """Information about a field in a service."""

    name: str
    type: str
    alias: str | None = None


@dataclass
class DataSummaryForLLM:
    """Summary of query results for LLM decision making.

    CRITICAL: Never pass all features to LLM. Pass statistics instead.
    """

    total_features: int
    returned_features: int
    field_statistics: dict[str, FieldStats]
    categorical_values: dict[str, list[str]]
    extent: Extent | None
    geometry_type: str
    fields: list[FieldInfo]
    sample_features: list[dict[str, Any]] = field(default_factory=list)

    def to_prompt_context(self) -> str:
        lines = [
            f"Total features: {self.total_features}",
            f"Returned features: {self.returned_features}",
            f"Geometry type: {self.geometry_type}",
        ]

        if self.extent:
            lines.append(f"Extent: [{self.extent.xmin:.4f}, {self.extent.ymin:.4f}] to [{self.extent.xmax:.4f}, {self.extent.ymax:.4f}]")
            span = self.extent.span
            lines.append(f"Geographic span: {span[0]:.4f} x {span[1]:.4f} degrees")

        if self.field_statistics:
            lines.append("\nNumeric field statistics:")
            for field_name, stats in self.field_statistics.items():
                lines.append(f"  {field_name}: min={stats.min}, max={stats.max}, avg={stats.avg:.2f}")

        if self.categorical_values:
            lines.append("\nCategorical field values:")
            for field_name, values in self.categorical_values.items():
                values_str = ", ".join(values[:10])
                if len(values) > 10:
                    values_str += f"... (+{len(values) - 10} more)"
                lines.append(f"  {field_name}: [{values_str}]")

        return "\n".join(lines)


@dataclass
class AgentDecision:
    """Record of a decision made by an agent."""

    agent: str
    decision_type: str
    input_context: str
    output: dict[str, Any]
    reasoning: str
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent": self.agent,
            "decision_type": self.decision_type,
            "input_context": self.input_context,
            "output": self.output,
            "reasoning": self.reasoning,
            "timestamp": self.timestamp.isoformat(),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "AgentDecision":
        return cls(
            agent=d["agent"],
            decision_type=d["decision_type"],
            input_context=d.get("input_context", ""),
            output=d.get("output", {}),
            reasoning=d.get("reasoning", ""),
            timestamp=datetime.fromisoformat(d["timestamp"]) if d.get("timestamp") else datetime.now(timezone.utc),
        )


@dataclass
class LayerState:
    """State of an active layer in the map."""

    layer_id: str
    layer_type: str
    service_url: str
    definition_expression: str = "1=1"
    renderer_type: str | None = None
    visible: bool = True
    feature_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "layer_id": self.layer_id,
            "layer_type": self.layer_type,
            "service_url": self.service_url,
            "definition_expression": self.definition_expression,
            "renderer_type": self.renderer_type,
            "visible": self.visible,
            "feature_count": self.feature_count,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "LayerState":
        return cls(
            layer_id=d["layer_id"],
            layer_type=d.get("layer_type", "unknown"),
            service_url=d.get("service_url", ""),
            definition_expression=d.get("definition_expression", "1=1"),
            renderer_type=d.get("renderer_type"),
            visible=d.get("visible", True),
            feature_count=d.get("feature_count", 0),
        )


@dataclass
class ConversationMessage:
    """A message in the conversation history."""

    role: str
    content: str
    intent: str | None = None
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "content": self.content,
            "intent": self.intent,
            "timestamp": self.timestamp.isoformat(),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ConversationMessage":
        return cls(
            role=d["role"],
            content=d["content"],
            intent=d.get("intent"),
            timestamp=datetime.fromisoformat(d["timestamp"]) if d.get("timestamp") else datetime.now(timezone.utc),
        )


@dataclass
class QueryResult:
    """Result of the last executed query.

    Stores everything the Visualizer needs for re-visualization so the
    re-visualize path never depends on transient metadata cache.
    """

    layer_type: str
    feature_count: int
    definition_expression: str
    service_url: str
    field_statistics: dict[str, Any] | None = None
    data_summary: DataSummaryForLLM | None = None
    visualization_hint: str | None = None
    visualization_field: str | None = None
    renderer_type: str | None = None
    # Fields needed for re-visualize (Visualizer contract)
    extent: dict[str, float] | None = None
    geometry_type: str = ""
    display_field: str = ""
    field_aliases: dict[str, str] | None = None
    categorical_field_values: dict[str, list[Any]] | None = None
    numeric_fields: list[str] | None = None
    string_fields: list[str] | None = None
    date_fields: list[str] | None = None
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict[str, Any]:
        return {
            "layer_type": self.layer_type,
            "feature_count": self.feature_count,
            "definition_expression": self.definition_expression,
            "service_url": self.service_url,
            "field_statistics": self.field_statistics,
            "extent": self.extent,
            "visualization_hint": self.visualization_hint,
            "visualization_field": self.visualization_field,
            "renderer_type": self.renderer_type,
            "geometry_type": self.geometry_type,
            "display_field": self.display_field,
            "field_aliases": self.field_aliases,
            "categorical_field_values": self.categorical_field_values,
            "numeric_fields": self.numeric_fields,
            "string_fields": self.string_fields,
            "date_fields": self.date_fields,
            "timestamp": self.timestamp.isoformat(),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "QueryResult":
        return cls(
            layer_type=d.get("layer_type", ""),
            feature_count=d.get("feature_count", 0),
            definition_expression=d.get("definition_expression", "1=1"),
            service_url=d.get("service_url", ""),
            field_statistics=d.get("field_statistics"),
            extent=d.get("extent"),
            visualization_hint=d.get("visualization_hint"),
            visualization_field=d.get("visualization_field"),
            renderer_type=d.get("renderer_type"),
            geometry_type=d.get("geometry_type", ""),
            display_field=d.get("display_field", ""),
            field_aliases=d.get("field_aliases"),
            categorical_field_values=d.get("categorical_field_values"),
            numeric_fields=d.get("numeric_fields"),
            string_fields=d.get("string_fields"),
            date_fields=d.get("date_fields"),
            timestamp=datetime.fromisoformat(d["timestamp"]) if d.get("timestamp") else datetime.now(timezone.utc),
        )


@dataclass
class SharedMemory:
    """Shared memory store for a session.

    Central state that all agents can read and write.
    Persists decisions, context, and cache across agent invocations.
    """

    session_id: str

    decision_history: list[AgentDecision] = field(default_factory=list)
    reasoning_chain: list[str] = field(default_factory=list)

    service_metadata_cache: dict[str, dict[str, Any]] = field(default_factory=dict)
    cache_timestamps: dict[str, float] = field(default_factory=dict)

    active_layers: dict[str, LayerState] = field(default_factory=dict)
    current_extent: Extent | None = None
    selected_layer_id: str | None = None

    messages: list[ConversationMessage] = field(default_factory=list)

    last_query_result: QueryResult | None = None
    pending_actions: list[dict[str, Any]] = field(default_factory=list)

    user_preferences: dict[str, Any] = field(default_factory=dict)

    last_activity: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def add_decision(self, decision: AgentDecision) -> None:
        self.decision_history.append(decision)
        if decision.reasoning:
            self.reasoning_chain.append(f"[{decision.agent}] {decision.reasoning}")

    def add_message(self, role: str, content: str, intent: str | None = None) -> None:
        self.messages.append(ConversationMessage(role=role, content=content, intent=intent))
        # Keep in-memory list bounded (matches serialization limit)
        if len(self.messages) > 12:
            self.messages = self.messages[-12:]

    def get_conversation_context(self, max_messages: int = 10) -> str:
        recent = self.messages[-max_messages:]
        lines = []
        for msg in recent:
            prefix = "User" if msg.role == "user" else "Assistant"
            lines.append(f"{prefix}: {msg.content}")
        return "\n".join(lines)

    def get_selected_layer(self) -> LayerState | None:
        if self.selected_layer_id and self.selected_layer_id in self.active_layers:
            return self.active_layers[self.selected_layer_id]
        return None

    def get_recent_decisions(self, agent: str | None = None, limit: int = 5) -> list[AgentDecision]:
        decisions = self.decision_history
        if agent:
            decisions = [d for d in decisions if d.agent == agent]
        return decisions[-limit:]

    def cache_service_metadata(self, service_url: str, metadata: dict[str, Any]) -> None:
        self.service_metadata_cache[service_url] = metadata
        self.cache_timestamps[service_url] = time.monotonic()

    def get_cached_metadata(self, service_url: str, max_age_seconds: int = 300) -> dict[str, Any] | None:
        cached = self.service_metadata_cache.get(service_url)
        if not cached:
            return None
        ts = self.cache_timestamps.get(service_url)
        if ts and (time.monotonic() - ts) > max_age_seconds:
            return None
        return cached

    def get_last_visualization_context(self) -> str:
        if not self.last_query_result:
            return ""
        qr = self.last_query_result
        parts = [
            f"Última consulta: capa '{qr.layer_type}', {qr.feature_count} features",
            f"Filtro: {qr.definition_expression}",
        ]
        if qr.visualization_field:
            parts.append(f"Visualizado por campo: {qr.visualization_field}")
        if qr.renderer_type:
            parts.append(f"Renderer: {qr.renderer_type}")
        if qr.visualization_hint:
            parts.append(f"Hint de visualización: {qr.visualization_hint}")
        return "\n".join(parts)

    def update_layer(self, layer_id: str, **updates: Any) -> None:
        if layer_id in self.active_layers:
            layer = self.active_layers[layer_id]
            for key, value in updates.items():
                if hasattr(layer, key):
                    setattr(layer, key, value)
        else:
            self.active_layers[layer_id] = LayerState(
                layer_id=layer_id,
                layer_type=updates.get("layer_type", "unknown"),
                service_url=updates.get("service_url", ""),
                definition_expression=updates.get("definition_expression", "1=1"),
                renderer_type=updates.get("renderer_type"),
                visible=updates.get("visible", True),
            )

    def clear_layers(self) -> None:
        self.active_layers.clear()
        self.selected_layer_id = None

    # ---------- serialisation ----------

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "decision_history": [d.to_dict() for d in self.decision_history[-20:]],
            "reasoning_chain": self.reasoning_chain[-20:],
            "active_layers": {k: v.to_dict() for k, v in self.active_layers.items()},
            "selected_layer_id": self.selected_layer_id,
            "messages": [m.to_dict() for m in self.messages[-12:]],
            "last_query_result": self.last_query_result.to_dict() if self.last_query_result else None,
            "user_preferences": {
                k: v for k, v in self.user_preferences.items()
                if k not in ("arcgis_token",)  # never persist tokens
            },
            "last_activity": self.last_activity.isoformat(),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "SharedMemory":
        m = cls(session_id=d["session_id"])
        m.decision_history = [AgentDecision.from_dict(x) for x in d.get("decision_history", [])]
        m.reasoning_chain = d.get("reasoning_chain", [])
        m.active_layers = {k: LayerState.from_dict(v) for k, v in d.get("active_layers", {}).items()}
        m.selected_layer_id = d.get("selected_layer_id")
        m.messages = [ConversationMessage.from_dict(x) for x in d.get("messages", [])]
        m.last_query_result = QueryResult.from_dict(d["last_query_result"]) if d.get("last_query_result") else None
        m.user_preferences = d.get("user_preferences", {})
        m.last_activity = datetime.fromisoformat(d["last_activity"]) if d.get("last_activity") else datetime.now(timezone.utc)
        return m


class MemoryStore:
    """In-process cache + Redis persistence for SharedMemory.

    During pipeline execution, SharedMemory lives in _local_cache.
    At the end of a pipeline run (finalize_node calls save()), the
    state is flushed to Redis for cross-restart persistence.
    """

    def __init__(self):
        self._local_cache: dict[str, SharedMemory] = {}

    def get_or_create(self, session_id: str) -> SharedMemory:
        """Get or create a SharedMemory instance (sync, from local cache)."""
        if session_id not in self._local_cache:
            self._local_cache[session_id] = SharedMemory(session_id=session_id)
        return self._local_cache[session_id]

    def get(self, session_id: str) -> SharedMemory | None:
        return self._local_cache.get(session_id)

    def delete(self, session_id: str) -> None:
        self._local_cache.pop(session_id, None)

    async def load_from_redis(self, session_id: str) -> SharedMemory:
        """Load SharedMemory from Redis into local cache, or create new."""
        from app.services.state.factory import get_state_backend

        backend = get_state_backend()
        data = await backend.get(f"memory:{session_id}")
        if data:
            try:
                memory = SharedMemory.from_dict(data)
                self._local_cache[session_id] = memory
                logger.debug(f"Loaded memory from Redis for {session_id}")
                return memory
            except Exception:
                logger.warning(f"Corrupt memory for {session_id}, creating fresh", exc_info=True)

        memory = SharedMemory(session_id=session_id)
        self._local_cache[session_id] = memory
        return memory

    async def save(self, session_id: str) -> None:
        """Flush SharedMemory to Redis with distributed lock."""
        from app.services.state.factory import get_state_backend
        from app.config import get_settings
        from datetime import timedelta

        memory = self._local_cache.get(session_id)
        if not memory:
            return

        backend = get_state_backend()
        lock_name = f"memory_save:{session_id}"

        if not await backend.acquire_lock(lock_name, timeout=10.0):
            logger.warning(f"Could not acquire lock for memory save: {session_id}")
            return

        try:
            memory.last_activity = datetime.now(timezone.utc)
            ttl = timedelta(minutes=get_settings().session_ttl_minutes)
            await backend.set(f"memory:{session_id}", memory.to_dict(), ttl=ttl)
            logger.debug(f"Saved memory to Redis for {session_id}")
        finally:
            await backend.release_lock(lock_name)

    def cleanup_local_cache(self, active_session_ids: set[str] | None = None) -> int:
        """Remove local cache entries not in active_session_ids."""
        if active_session_ids is None:
            return 0
        to_remove = [sid for sid in self._local_cache if sid not in active_session_ids]
        for sid in to_remove:
            del self._local_cache[sid]
        if to_remove:
            logger.info(f"Cleaned up {len(to_remove)} local memory caches")
        return len(to_remove)


# Global memory store instance
_memory_store: MemoryStore | None = None
_memory_store_lock = __import__("threading").Lock()


def get_memory_store() -> MemoryStore:
    """Get the global MemoryStore instance."""
    global _memory_store
    if _memory_store is None:
        with _memory_store_lock:
            if _memory_store is None:
                _memory_store = MemoryStore()
    return _memory_store
