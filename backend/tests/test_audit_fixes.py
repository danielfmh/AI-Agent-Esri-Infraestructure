"""Tests for audit fixes: singletons, Redis lock, timeout indicator, memory extent."""

import threading
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import timedelta


class TestSingletonLocking:
    """C4: All singletons must use double-checked locking."""

    def test_auth_manager_has_lock(self):
        import app.services.auth_manager as mod
        assert hasattr(mod, '_auth_manager_lock')
        assert isinstance(mod._auth_manager_lock, type(threading.Lock()))

    def test_llm_factory_has_lock(self):
        import app.services.llm.factory as mod
        assert hasattr(mod, '_llm_lock')
        assert isinstance(mod._llm_lock, type(threading.Lock()))

    def test_state_factory_has_lock(self):
        import app.services.state.factory as mod
        assert hasattr(mod, '_backend_lock')
        assert isinstance(mod._backend_lock, type(threading.Lock()))

    def test_gp_engine_has_lock(self):
        import app.services.arcgis.gp_engine as mod
        assert hasattr(mod, '_gp_engine_lock')

    def test_memory_store_has_lock(self):
        import app.a2a.memory as mod
        assert hasattr(mod, '_memory_store_lock')


class TestTimeoutIndicator:
    """H2: LLM timeout must return identifiable error, not empty dict."""

    @pytest.mark.asyncio
    async def test_timeout_returns_error_key(self):
        import asyncio
        from app.a2a.base_agent import BaseA2AAgent
        from app.a2a.registry import AgentContext, AgentResult

        # Concrete subclass for testing
        class _TestAgent(BaseA2AAgent):
            async def run(self, context: AgentContext) -> AgentResult:
                return AgentResult(agent=self.name, output={})

        # Create a mock LLM that times out
        mock_llm = MagicMock()
        mock_llm.structured_output = AsyncMock(side_effect=asyncio.TimeoutError())
        from app.services.llm.base import LLMUsage
        mock_llm.last_usage = LLMUsage()

        agent = _TestAgent("test_agent", mock_llm)
        result = await agent.llm_structured("system", "user")

        assert "_error" in result
        assert result["_error"] == "timeout"
        assert result["_timeout"] is True


class TestQueryResultExtent:
    """H3: QueryResult must store extent for re-visualize path."""

    def test_query_result_has_extent_field(self):
        from app.a2a.memory import QueryResult
        qr = QueryResult(
            layer_type="test",
            feature_count=10,
            definition_expression="1=1",
            service_url="https://example.com",
            extent={"xmin": -70, "ymin": -33, "xmax": 139, "ymax": 35},
        )
        assert qr.extent is not None
        assert qr.extent["xmin"] == -70

    def test_query_result_extent_serialization(self):
        from app.a2a.memory import QueryResult
        qr = QueryResult(
            layer_type="test",
            feature_count=10,
            definition_expression="1=1",
            service_url="https://example.com",
            extent={"xmin": 1, "ymin": 2, "xmax": 3, "ymax": 4},
        )
        d = qr.to_dict()
        assert "extent" in d
        assert d["extent"]["xmin"] == 1

        restored = QueryResult.from_dict(d)
        assert restored.extent == qr.extent


class TestRedisDistributedLock:
    """C1: MemoryStore.save() must use Redis distributed lock."""

    @pytest.mark.asyncio
    async def test_save_acquires_and_releases_lock(self):
        from app.a2a.memory import MemoryStore, SharedMemory

        store = MemoryStore()
        store._local_cache["test-session"] = SharedMemory(session_id="test-session")

        mock_backend = MagicMock()
        mock_backend.acquire_lock = AsyncMock(return_value=True)
        mock_backend.release_lock = AsyncMock()
        mock_backend.set = AsyncMock()

        mock_settings = MagicMock()
        mock_settings.session_ttl_minutes = 60

        with patch("app.services.state.factory.get_state_backend", return_value=mock_backend), \
             patch("app.config.get_settings", return_value=mock_settings):
            await store.save("test-session")

        mock_backend.acquire_lock.assert_called_once_with("memory_save:test-session", timeout=10.0)
        mock_backend.set.assert_called_once()
        mock_backend.release_lock.assert_called_once_with("memory_save:test-session")

    @pytest.mark.asyncio
    async def test_save_skips_when_lock_unavailable(self):
        from app.a2a.memory import MemoryStore, SharedMemory

        store = MemoryStore()
        store._local_cache["test-session"] = SharedMemory(session_id="test-session")

        mock_backend = MagicMock()
        mock_backend.acquire_lock = AsyncMock(return_value=False)
        mock_backend.set = AsyncMock()

        with patch("app.services.state.factory.get_state_backend", return_value=mock_backend):
            await store.save("test-session")

        mock_backend.set.assert_not_called()


class TestConfigValidation:
    """C3: Production requires non-default session secrets."""

    def test_default_session_secret_fails_in_production(self):
        from app.config import Settings

        with pytest.raises(ValueError, match="SESSION_SIGNING_SECRET"):
            Settings(
                debug=False,
                session_signing_secret="",
                session_secret_key="some-real-key",
            )

    def test_default_session_key_fails_in_production(self):
        from app.config import Settings

        with pytest.raises(ValueError, match="SESSION_SECRET_KEY"):
            Settings(
                debug=False,
                session_signing_secret="a" * 64,
                session_secret_key="change-this-secret-key-in-production",
            )

    def test_debug_mode_allows_defaults(self):
        from app.config import Settings

        settings = Settings(
            debug=True,
            session_signing_secret="",
            session_secret_key="change-this-secret-key-in-production",
        )
        assert settings.debug is True
        assert len(settings.session_signing_secret) == 64  # auto-generated


class TestDeadCodeRemoval:
    """Verify dead code was properly removed."""

    def test_stats_display_config_removed(self):
        from app.models import schemas
        assert not hasattr(schemas, 'StatsDisplayConfig')

    def test_get_first_service_removed(self):
        from app.services.arcgis.service_registry import DynamicServiceRegistry
        assert not hasattr(DynamicServiceRegistry, 'get_first_service')
