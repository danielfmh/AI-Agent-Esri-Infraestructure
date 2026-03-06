"""Session manager for conversation history and map state.

Uses Redis (via StateBackend) for persistent session storage.
Key pattern: session:{session_id}

DynamicServiceRegistry is kept as an in-process cache since it contains
non-serialisable objects; it is rebuilt from auth session layers on demand.
"""

import logging
from datetime import datetime, timedelta
from typing import Any

from app.config import get_settings
from app.models.session import SessionState
from app.services.auth_manager import get_auth_manager, AuthManager
from app.services.arcgis.service_registry import DynamicServiceRegistry
from app.services.state.factory import get_state_backend

logger = logging.getLogger(__name__)


def _session_key(session_id: str) -> str:
    return f"session:{session_id}"


class SessionManager:
    """Manages session state including conversation history and map state.

    Session data is persisted in Redis; DynamicServiceRegistry is kept as
    a local in-process cache and rebuilt from auth layers when missing.
    """

    def __init__(self, auth_manager: AuthManager | None = None):
        self._auth_manager = auth_manager or get_auth_manager()
        self._dynamic_registries: dict[str, DynamicServiceRegistry] = {}

    @property
    def _backend(self):
        return get_state_backend()

    def _ttl(self) -> timedelta:
        return timedelta(minutes=get_settings().session_ttl_minutes)

    # ---------- persistence helpers ----------

    async def _load(self, session_id: str) -> SessionState | None:
        data = await self._backend.get(_session_key(session_id))
        if data is None:
            return None
        try:
            return SessionState.from_dict(data)
        except Exception:
            logger.warning(f"Corrupt session state {session_id}, deleting")
            await self._backend.delete(_session_key(session_id))
            return None

    async def _save(self, session: SessionState) -> None:
        await self._backend.set(
            _session_key(session.session_id),
            session.to_dict(),
            ttl=self._ttl(),
        )

    # ---------- public API ----------

    async def get_or_create(self, session_id: str) -> SessionState:
        """Get an existing session or create a new one."""
        session = await self._load(session_id)
        if session is None:
            session = SessionState(session_id=session_id)
            await self._save(session)
            logger.info(f"Created new session state: {session_id}")
        return session

    async def get_session(self, session_id: str) -> SessionState | None:
        """Get a session if it exists."""
        return await self._load(session_id)

    async def delete(self, session_id: str) -> None:
        """Delete a session and its dynamic registry."""
        await self._backend.delete(_session_key(session_id))
        self._dynamic_registries.pop(session_id, None)
        logger.info(f"Deleted session state: {session_id}")

    # ==================== Auth Integration ====================

    async def initialize_from_auth(self, session_id: str) -> bool:
        """Initialize session state from authenticated session."""
        auth_session = await self._auth_manager.get_session(session_id)
        if not auth_session:
            logger.warning(f"No auth session for: {session_id}")
            return False

        await self.get_or_create(session_id)

        if auth_session.selected_map:
            layers = [layer.model_dump() for layer in auth_session.selected_map.layers]
            self._dynamic_registries[session_id] = DynamicServiceRegistry(layers)
            logger.info(
                f"Built dynamic registry with {len(layers)} layers for {session_id}"
            )

        return True

    async def get_dynamic_registry(self, session_id: str) -> DynamicServiceRegistry:
        """Get the dynamic service registry for a session.

        Falls back to empty registry if not initialized.
        """
        if session_id not in self._dynamic_registries:
            auth_session = await self._auth_manager.get_session(session_id)
            if auth_session and auth_session.selected_map:
                layers = [layer.model_dump() for layer in auth_session.selected_map.layers]
                self._dynamic_registries[session_id] = DynamicServiceRegistry(layers)
            else:
                self._dynamic_registries[session_id] = DynamicServiceRegistry()

        return self._dynamic_registries[session_id]

    async def update_registry_from_map(self, session_id: str, layers: list[dict]) -> None:
        """Update the dynamic registry when a new map is selected."""
        self._dynamic_registries[session_id] = DynamicServiceRegistry(layers)
        logger.info(
            f"Updated dynamic registry with {len(layers)} layers for {session_id}"
        )

    # ==================== Conversation ====================

    async def add_user_message(
        self,
        session_id: str,
        content: str,
        intent: str | None = None,
    ) -> None:
        """Add a user message to conversation history."""
        session = await self.get_or_create(session_id)
        session.add_message(role="user", content=content, intent=intent)
        await self._save(session)
        logger.debug(f"Added user message to session {session_id}: {content[:50]}...")

    async def add_assistant_message(
        self,
        session_id: str,
        content: str,
        intent: str | None = None,
        layer_affected: str | None = None,
    ) -> None:
        """Add an assistant message to conversation history."""
        session = await self.get_or_create(session_id)
        session.add_message(
            role="assistant", content=content, intent=intent, layer_affected=layer_affected,
        )
        await self._save(session)
        logger.debug(f"Added assistant message to session {session_id}: {content[:50]}...")

    # ==================== Layer State ====================

    async def update_layer(
        self, session_id: str, layer_id: str, **updates: Any,
    ) -> None:
        """Update or create a layer's state."""
        session = await self.get_or_create(session_id)
        session.update_layer(layer_id, **updates)
        await self._save(session)

    async def set_selected_layer(self, session_id: str, layer_id: str | None) -> None:
        """Set the currently selected layer."""
        session = await self.get_or_create(session_id)
        session.set_selected_layer(layer_id)
        await self._save(session)

    async def remove_layer(self, session_id: str, layer_id: str) -> None:
        """Remove a layer from active layers."""
        session = await self.get_or_create(session_id)
        session.remove_layer(layer_id)
        await self._save(session)

    async def clear_layers(self, session_id: str) -> None:
        """Clear all active layers."""
        session = await self.get_or_create(session_id)
        session.active_layers.clear()
        session.selected_layer_id = None
        await self._save(session)

    # ==================== Map View ====================

    async def update_map_view(
        self,
        session_id: str,
        center: tuple[float, float] | None = None,
        zoom: float | None = None,
        tilt: float | None = None,
        heading: float | None = None,
        extent: dict[str, float] | None = None,
    ) -> None:
        """Update the map view state."""
        session = await self.get_or_create(session_id)
        session.update_map_view(
            center=center, zoom=zoom, tilt=tilt, heading=heading, extent=extent,
        )
        await self._save(session)

    # ==================== Query Results ====================

    async def store_query_result(
        self,
        session_id: str,
        layer_type: str,
        feature_count: int,
        definition_expression: str,
        field_statistics: dict[str, Any] | None = None,
    ) -> None:
        """Store summary of the last query result."""
        session = await self.get_or_create(session_id)
        session.store_query_result(
            layer_type=layer_type,
            feature_count=feature_count,
            definition_expression=definition_expression,
            field_statistics=field_statistics,
        )
        await self._save(session)

    # ==================== Context for Agents ====================

    async def get_context_for_agents(self, session_id: str) -> dict[str, Any]:
        """Get full session context for injection into agent state."""
        session = await self.get_or_create(session_id)
        registry = await self.get_dynamic_registry(session_id)

        selected_layer = session.get_selected_layer()

        return {
            "conversation_history": session.get_conversation_context(),
            "map_context": session.get_map_context(),
            "selected_layer": (
                {
                    "layer_id": selected_layer.layer_id,
                    "layer_title": selected_layer.layer_title,
                    "service_url": selected_layer.service_url,
                    "definition_expression": selected_layer.definition_expression,
                    "renderer_type": selected_layer.renderer_type,
                }
                if selected_layer
                else None
            ),
            "selected_layer_info": session.get_selected_layer_info(),
            "available_services": registry.get_available_services_for_llm(),
            "service_keys": registry.get_service_keys(),
            "service_names": registry.get_service_names(),
            "last_query_result": (
                {
                    "layer_type": session.last_query_result.layer_type,
                    "feature_count": session.last_query_result.feature_count,
                    "definition_expression": session.last_query_result.definition_expression,
                }
                if session.last_query_result
                else None
            ),
        }

    async def get_selected_layer_for_refinement(
        self, session_id: str
    ) -> tuple[str | None, str | None, str | None]:
        """Get info about the selected layer for query refinement."""
        session = await self.get_or_create(session_id)
        layer = session.get_selected_layer()

        if not layer:
            return None, None, None

        return layer.service_url, layer.definition_expression, layer.layer_title

    # ==================== Cleanup ====================

    async def cleanup_expired_sessions(self, max_idle_minutes: int = 60) -> int:
        """Redis TTL handles expiration. Clean up local registry caches."""
        # Clean up local caches for sessions that are no longer in Redis
        to_remove = []
        for session_id in list(self._dynamic_registries.keys()):
            exists = await self._backend.exists(_session_key(session_id))
            if not exists:
                to_remove.append(session_id)

        for session_id in to_remove:
            del self._dynamic_registries[session_id]

        if to_remove:
            logger.info(f"Cleaned up {len(to_remove)} local registry caches")

        return len(to_remove)


# Singleton instance
_session_manager: SessionManager | None = None


def get_session_manager() -> SessionManager:
    """Get the global SessionManager instance."""
    global _session_manager
    if _session_manager is None:
        _session_manager = SessionManager()
    return _session_manager
