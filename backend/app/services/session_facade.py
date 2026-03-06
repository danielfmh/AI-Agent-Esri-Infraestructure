"""Session Facade - Unified interface for session and auth management.

This facade combines AuthManager and SessionManager functionality
into a single interface, simplifying token management and session context.
All methods that touch Redis are async.
"""

import logging
from typing import Any

from app.models.auth import AuthenticatedSession, SelectedMap, WebMapInfo, WebMapLayer
from app.services.auth_manager import AuthManager, get_auth_manager
from app.services.session_manager import SessionManager, get_session_manager
from app.services.arcgis.service_registry import DynamicServiceRegistry

logger = logging.getLogger(__name__)


class SessionFacade:
    """Unified facade for session and authentication management."""

    def __init__(
        self,
        auth_manager: AuthManager | None = None,
        session_manager: SessionManager | None = None,
    ):
        self._auth = auth_manager or get_auth_manager()
        self._session = session_manager or get_session_manager()

    # ==================== Token Management ====================

    async def get_valid_token(self, session_id: str) -> str | None:
        return await self._auth.get_valid_token(session_id)

    async def store_tokens(
        self,
        session_id: str,
        access_token: str,
        refresh_token: str,
        expires_in: int,
        username: str,
        portal_url: str,
    ) -> AuthenticatedSession:
        session = await self._auth.store_tokens(
            session_id=session_id,
            access_token=access_token,
            refresh_token=refresh_token,
            expires_in=expires_in,
            username=username,
            portal_url=portal_url,
        )
        await self._session.get_or_create(session_id)
        return session

    async def refresh_token(self, session_id: str) -> bool:
        return await self._auth.refresh_token(session_id)

    async def is_authenticated(self, session_id: str) -> bool:
        auth_session = await self._auth.get_session(session_id)
        if not auth_session:
            return False
        return not auth_session.is_token_expired()

    # ==================== Session State ====================

    async def get_or_create_session(self, session_id: str) -> None:
        await self._session.get_or_create(session_id)

    async def add_user_message(
        self, session_id: str, content: str, intent: str | None = None,
    ) -> None:
        await self._session.add_user_message(session_id, content, intent)

    async def add_assistant_message(
        self,
        session_id: str,
        content: str,
        intent: str | None = None,
        layer_affected: str | None = None,
    ) -> None:
        await self._session.add_assistant_message(
            session_id, content, intent, layer_affected
        )

    # ==================== Map & Layer Management ====================

    async def get_user_maps(
        self, session_id: str, max_results: int = 100
    ) -> list[WebMapInfo]:
        return await self._auth.get_user_maps(session_id, max_results)

    async def select_map(
        self, session_id: str, map_id: str, map_title: str
    ) -> SelectedMap | None:
        selected_map = await self._auth.select_map(session_id, map_id, map_title)
        if selected_map:
            layers = [layer.model_dump() for layer in selected_map.layers]
            await self._session.update_registry_from_map(session_id, layers)
        return selected_map

    async def get_selected_map(self, session_id: str) -> SelectedMap | None:
        return await self._auth.get_selected_map(session_id)

    async def get_available_layers(self, session_id: str) -> list[WebMapLayer]:
        return await self._auth.get_available_layers(session_id)

    async def update_layer(
        self, session_id: str, layer_id: str, **updates: Any,
    ) -> None:
        await self._session.update_layer(session_id, layer_id, **updates)

    async def set_selected_layer(self, session_id: str, layer_id: str | None) -> None:
        await self._session.set_selected_layer(session_id, layer_id)

    async def remove_layer(self, session_id: str, layer_id: str) -> None:
        await self._session.remove_layer(session_id, layer_id)

    async def clear_layers(self, session_id: str) -> None:
        await self._session.clear_layers(session_id)

    async def update_map_view(
        self,
        session_id: str,
        center: tuple[float, float] | None = None,
        zoom: float | None = None,
        tilt: float | None = None,
        heading: float | None = None,
        extent: dict[str, float] | None = None,
    ) -> None:
        await self._session.update_map_view(
            session_id, center, zoom, tilt, heading, extent
        )

    # ==================== Dynamic Registry ====================

    async def get_dynamic_registry(self, session_id: str) -> DynamicServiceRegistry:
        return await self._session.get_dynamic_registry(session_id)

    # ==================== Context for Agents ====================

    async def get_context_for_agents(self, session_id: str) -> dict[str, Any]:
        return await self._session.get_context_for_agents(session_id)

    async def store_query_result(
        self,
        session_id: str,
        layer_type: str,
        feature_count: int,
        definition_expression: str,
        field_statistics: dict[str, Any] | None = None,
    ) -> None:
        await self._session.store_query_result(
            session_id, layer_type, feature_count,
            definition_expression, field_statistics
        )

    # ==================== Initialization ====================

    async def initialize_session(self, session_id: str) -> bool:
        return await self._session.initialize_from_auth(session_id)

    # ==================== Cleanup ====================

    async def delete_session(self, session_id: str) -> None:
        await self._auth.delete_session(session_id)
        await self._session.delete(session_id)
        logger.info(f"Deleted session completely: {session_id}")

    async def cleanup_expired_sessions(self, max_idle_minutes: int = 60) -> int:
        auth_cleaned = await self._auth.cleanup_expired_sessions(max_idle_minutes)
        session_cleaned = await self._session.cleanup_expired_sessions(max_idle_minutes)
        return max(auth_cleaned, session_cleaned)

    # ==================== Direct Access (for compatibility) ====================

    @property
    def auth_manager(self) -> AuthManager:
        return self._auth

    @property
    def session_manager(self) -> SessionManager:
        return self._session


# Singleton instance
_session_facade: SessionFacade | None = None


def get_session_facade() -> SessionFacade:
    """Get the global SessionFacade instance."""
    global _session_facade
    if _session_facade is None:
        _session_facade = SessionFacade()
    return _session_facade
