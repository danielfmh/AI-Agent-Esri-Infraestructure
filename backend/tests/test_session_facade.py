"""Unit tests for SessionFacade."""

import pytest
from unittest.mock import MagicMock, AsyncMock, patch

from app.services.session_facade import SessionFacade, get_session_facade


class TestSessionFacade:
    """Tests for SessionFacade."""

    def setup_method(self):
        """Set up test fixtures."""
        self.mock_auth = MagicMock()
        self.mock_session = MagicMock()
        self.facade = SessionFacade(
            auth_manager=self.mock_auth,
            session_manager=self.mock_session
        )

    # ==================== Token Management ====================

    @pytest.mark.asyncio
    async def test_get_valid_token_delegates_to_auth(self):
        """Test that get_valid_token delegates to auth_manager."""
        self.mock_auth.get_valid_token = AsyncMock(return_value="test-token")

        token = await self.facade.get_valid_token("session-123")

        self.mock_auth.get_valid_token.assert_called_once_with("session-123")
        assert token == "test-token"

    @pytest.mark.asyncio
    async def test_store_tokens_creates_session_state(self):
        """Test that store_tokens also creates session state."""
        mock_session = MagicMock()
        self.mock_auth.store_tokens = AsyncMock(return_value=mock_session)

        await self.facade.store_tokens(
            session_id="session-123",
            access_token="token",
            refresh_token="refresh",
            expires_in=3600,
            username="user",
            portal_url="https://portal.com"
        )

        self.mock_auth.store_tokens.assert_called_once()
        self.mock_session.get_or_create.assert_called_once_with("session-123")

    @pytest.mark.asyncio
    async def test_refresh_token_delegates_to_auth(self):
        """Test that refresh_token delegates to auth_manager."""
        self.mock_auth.refresh_token = AsyncMock(return_value=True)

        result = await self.facade.refresh_token("session-123")

        self.mock_auth.refresh_token.assert_called_once_with("session-123")
        assert result is True

    def test_is_authenticated_checks_token_expiry(self):
        """Test that is_authenticated checks token expiry."""
        mock_auth_session = MagicMock()
        mock_auth_session.is_token_expired.return_value = False
        self.mock_auth.get_session.return_value = mock_auth_session

        assert self.facade.is_authenticated("session-123") is True

        mock_auth_session.is_token_expired.return_value = True
        assert self.facade.is_authenticated("session-123") is False

    def test_is_authenticated_returns_false_for_missing_session(self):
        """Test that is_authenticated returns False for missing session."""
        self.mock_auth.get_session.return_value = None

        assert self.facade.is_authenticated("nonexistent") is False

    # ==================== Session State ====================

    def test_add_user_message_delegates_to_session(self):
        """Test that add_user_message delegates to session_manager."""
        self.facade.add_user_message("session-123", "Hello", "greeting")

        self.mock_session.add_user_message.assert_called_once_with(
            "session-123", "Hello", "greeting"
        )

    def test_add_assistant_message_delegates_to_session(self):
        """Test that add_assistant_message delegates to session_manager."""
        self.facade.add_assistant_message(
            "session-123", "Response", "query", "layer-1"
        )

        self.mock_session.add_assistant_message.assert_called_once_with(
            "session-123", "Response", "query", "layer-1"
        )

    # ==================== Map & Layer Management ====================

    @pytest.mark.asyncio
    async def test_get_user_maps_delegates_to_auth(self):
        """Test that get_user_maps delegates to auth_manager."""
        mock_maps = [MagicMock(), MagicMock()]
        self.mock_auth.get_user_maps = AsyncMock(return_value=mock_maps)

        maps = await self.facade.get_user_maps("session-123", max_results=50)

        self.mock_auth.get_user_maps.assert_called_once_with("session-123", 50)
        assert maps == mock_maps

    @pytest.mark.asyncio
    async def test_select_map_updates_registry(self):
        """Test that select_map updates the dynamic registry."""
        mock_selected = MagicMock()
        mock_selected.layers = [MagicMock(), MagicMock()]
        for i, layer in enumerate(mock_selected.layers):
            layer.model_dump.return_value = {"id": f"layer-{i}"}

        self.mock_auth.select_map = AsyncMock(return_value=mock_selected)

        result = await self.facade.select_map("session-123", "map-id", "Map Title")

        self.mock_auth.select_map.assert_called_once_with(
            "session-123", "map-id", "Map Title"
        )
        self.mock_session.update_registry_from_map.assert_called_once()
        assert result == mock_selected

    @pytest.mark.asyncio
    async def test_select_map_returns_none_on_failure(self):
        """Test that select_map returns None on failure."""
        self.mock_auth.select_map = AsyncMock(return_value=None)

        result = await self.facade.select_map("session-123", "map-id", "Map Title")

        assert result is None
        self.mock_session.update_registry_from_map.assert_not_called()

    def test_update_layer_delegates_to_session(self):
        """Test that update_layer delegates to session_manager."""
        self.facade.update_layer("session-123", "layer-1", visible=True)

        self.mock_session.update_layer.assert_called_once_with(
            "session-123", "layer-1", visible=True
        )

    def test_set_selected_layer_delegates_to_session(self):
        """Test that set_selected_layer delegates to session_manager."""
        self.facade.set_selected_layer("session-123", "layer-1")

        self.mock_session.set_selected_layer.assert_called_once_with(
            "session-123", "layer-1"
        )

    def test_remove_layer_delegates_to_session(self):
        """Test that remove_layer delegates to session_manager."""
        self.facade.remove_layer("session-123", "layer-1")

        self.mock_session.remove_layer.assert_called_once_with("session-123", "layer-1")

    def test_clear_layers_delegates_to_session(self):
        """Test that clear_layers delegates to session_manager."""
        self.facade.clear_layers("session-123")

        self.mock_session.clear_layers.assert_called_once_with("session-123")

    def test_update_map_view_delegates_to_session(self):
        """Test that update_map_view delegates to session_manager."""
        self.facade.update_map_view(
            "session-123",
            center=(-99.1, 19.4),
            zoom=10,
            tilt=45,
            heading=0
        )

        self.mock_session.update_map_view.assert_called_once_with(
            "session-123", (-99.1, 19.4), 10, 45, 0, None
        )

    # ==================== Dynamic Registry ====================

    def test_get_dynamic_registry_delegates_to_session(self):
        """Test that get_dynamic_registry delegates to session_manager."""
        mock_registry = MagicMock()
        self.mock_session.get_dynamic_registry.return_value = mock_registry

        registry = self.facade.get_dynamic_registry("session-123")

        self.mock_session.get_dynamic_registry.assert_called_once_with("session-123")
        assert registry == mock_registry

    # ==================== Context for Agents ====================

    def test_get_context_for_agents_delegates_to_session(self):
        """Test that get_context_for_agents delegates to session_manager."""
        mock_context = {"conversation_history": "test", "map_context": "test"}
        self.mock_session.get_context_for_agents.return_value = mock_context

        context = self.facade.get_context_for_agents("session-123")

        self.mock_session.get_context_for_agents.assert_called_once_with("session-123")
        assert context == mock_context

    def test_store_query_result_delegates_to_session(self):
        """Test that store_query_result delegates to session_manager."""
        self.facade.store_query_result(
            "session-123", "terremotos", 100, "1=1", {"mag": {"min": 1, "max": 9}}
        )

        self.mock_session.store_query_result.assert_called_once_with(
            "session-123", "terremotos", 100, "1=1", {"mag": {"min": 1, "max": 9}}
        )

    # ==================== Cleanup ====================

    def test_delete_session_removes_both(self):
        """Test that delete_session removes from both managers."""
        self.facade.delete_session("session-123")

        self.mock_auth.delete_session.assert_called_once_with("session-123")
        self.mock_session.delete.assert_called_once_with("session-123")

    def test_cleanup_expired_sessions_calls_both(self):
        """Test that cleanup_expired_sessions calls both managers."""
        self.mock_auth.cleanup_expired_sessions.return_value = 3
        self.mock_session.cleanup_expired_sessions.return_value = 2

        count = self.facade.cleanup_expired_sessions(30)

        self.mock_auth.cleanup_expired_sessions.assert_called_once_with(30)
        self.mock_session.cleanup_expired_sessions.assert_called_once_with(30)
        assert count == 3  # Returns max

    # ==================== Direct Access ====================

    def test_auth_manager_property(self):
        """Test that auth_manager property returns the auth manager."""
        assert self.facade.auth_manager == self.mock_auth

    def test_session_manager_property(self):
        """Test that session_manager property returns the session manager."""
        assert self.facade.session_manager == self.mock_session


class TestSessionFacadeSingleton:
    """Tests for SessionFacade singleton."""

    def test_get_session_facade_returns_same_instance(self):
        """Test that get_session_facade returns the same instance."""
        # Reset singleton for test
        import app.services.session_facade as facade_module
        facade_module._session_facade = None

        with patch('app.services.session_facade.get_auth_manager') as mock_get_auth, \
             patch('app.services.session_facade.get_session_manager') as mock_get_session:

            mock_get_auth.return_value = MagicMock()
            mock_get_session.return_value = MagicMock()

            facade1 = get_session_facade()
            facade2 = get_session_facade()

            assert facade1 is facade2


class TestSessionFacadeIntegration:
    """Integration-style tests for SessionFacade."""

    @pytest.mark.asyncio
    async def test_full_session_lifecycle(self):
        """Test a complete session lifecycle through the facade."""
        mock_auth = MagicMock()
        mock_session = MagicMock()

        # Setup mocks
        mock_auth_session = MagicMock()
        mock_auth_session.is_token_expired.return_value = False
        mock_auth.get_session.return_value = mock_auth_session
        mock_auth.store_tokens = AsyncMock(return_value=mock_auth_session)
        mock_auth.get_valid_token = AsyncMock(return_value="valid-token")
        mock_auth.get_user_maps = AsyncMock(return_value=[MagicMock(id="map-1")])

        mock_selected_map = MagicMock()
        mock_selected_map.layers = []
        mock_auth.select_map = AsyncMock(return_value=mock_selected_map)

        facade = SessionFacade(mock_auth, mock_session)

        # 1. Store tokens
        await facade.store_tokens(
            "session-1", "token", "refresh", 3600, "user", "https://portal.com"
        )

        # 2. Check authentication
        assert facade.is_authenticated("session-1") is True

        # 3. Get valid token
        token = await facade.get_valid_token("session-1")
        assert token == "valid-token"

        # 4. Get user maps
        maps = await facade.get_user_maps("session-1")
        assert len(maps) == 1

        # 5. Select map
        selected = await facade.select_map("session-1", "map-1", "Test Map")
        assert selected == mock_selected_map

        # 6. Add messages
        facade.add_user_message("session-1", "Hello")
        facade.add_assistant_message("session-1", "Hi there!")

        # 7. Get context
        facade.get_context_for_agents("session-1")

        # 8. Cleanup
        facade.delete_session("session-1")

        # Verify cleanup was called
        mock_auth.delete_session.assert_called_once_with("session-1")
        mock_session.delete.assert_called_once_with("session-1")
