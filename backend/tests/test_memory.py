"""Tests for app/a2a/memory.py — SharedMemory, serialization, cache TTL."""

from unittest.mock import patch

import pytest

from app.a2a.memory import SharedMemory, FieldStats, QueryResult


class TestSharedMemoryMessages:
    def test_add_message_and_retrieve(self):
        mem = SharedMemory(session_id="s1")
        mem.add_message("user", "hello")
        mem.add_message("assistant", "hi there")
        assert len(mem.messages) == 2
        assert mem.messages[0].role == "user"
        assert mem.messages[1].content == "hi there"

    def test_messages_bounded_to_12(self):
        mem = SharedMemory(session_id="s1")
        for i in range(15):
            mem.add_message("user", f"msg-{i}")
        assert len(mem.messages) == 12
        # Oldest messages dropped
        assert mem.messages[0].content == "msg-3"
        assert mem.messages[-1].content == "msg-14"

    def test_get_conversation_context_format(self):
        mem = SharedMemory(session_id="s1")
        mem.add_message("user", "show earthquakes")
        mem.add_message("assistant", "Found 10 earthquakes")
        ctx = mem.get_conversation_context()
        assert "User: show earthquakes" in ctx
        assert "Assistant: Found 10 earthquakes" in ctx


class TestSharedMemoryCache:
    def test_cache_and_retrieve(self):
        mem = SharedMemory(session_id="s1")
        meta = {"geometryType": "esriGeometryPoint", "fields": []}
        mem.cache_service_metadata("https://example.com/0", meta)
        cached = mem.get_cached_metadata("https://example.com/0")
        assert cached == meta

    def test_cache_miss(self):
        mem = SharedMemory(session_id="s1")
        assert mem.get_cached_metadata("https://nonexistent.com/0") is None

    def test_cache_expired(self):
        mem = SharedMemory(session_id="s1")
        mem.cache_service_metadata("https://example.com/0", {"data": True})
        # Simulate time passing beyond TTL
        with patch("app.a2a.memory.time.monotonic", return_value=mem.cache_timestamps["https://example.com/0"] + 301):
            assert mem.get_cached_metadata("https://example.com/0", max_age_seconds=300) is None


class TestSharedMemorySerialization:
    def test_round_trip(self):
        mem = SharedMemory(session_id="s1")
        mem.add_message("user", "test")
        mem.last_query_result = QueryResult(
            layer_type="terremotos",
            feature_count=50,
            definition_expression="magnitude > 3",
            service_url="https://example.com/0",
            visualization_field="magnitude",
        )
        data = mem.to_dict()
        restored = SharedMemory.from_dict(data)
        assert restored.session_id == "s1"
        assert len(restored.messages) == 1
        assert restored.last_query_result.layer_type == "terremotos"
        assert restored.last_query_result.visualization_field == "magnitude"

    def test_to_dict_filters_arcgis_token(self):
        mem = SharedMemory(session_id="s1")
        mem.user_preferences["arcgis_token"] = "secret-token"
        mem.user_preferences["map_context"] = "some context"
        data = mem.to_dict()
        assert "arcgis_token" not in data["user_preferences"]
        assert data["user_preferences"]["map_context"] == "some context"


class TestFieldStatsSerialization:
    def test_round_trip(self):
        fs = FieldStats(min=0.5, max=9.1, avg=4.2, std=1.5, count=100)
        data = fs.to_dict()
        restored = FieldStats.from_dict(data)
        assert restored.min == 0.5
        assert restored.max == 9.1
        assert restored.avg == 4.2
        assert restored.std == 1.5
        assert restored.count == 100


class TestQueryResultSerialization:
    def test_round_trip(self):
        qr = QueryResult(
            layer_type="hospitales",
            feature_count=25,
            definition_expression="tipo = 'urgencias'",
            service_url="https://example.com/1",
            field_statistics={"beds": {"min": 10, "max": 500}},
            visualization_hint="color by type",
            visualization_field="tipo",
            renderer_type="unique-value",
        )
        data = qr.to_dict()
        restored = QueryResult.from_dict(data)
        assert restored.layer_type == "hospitales"
        assert restored.feature_count == 25
        assert restored.visualization_field == "tipo"
        assert restored.renderer_type == "unique-value"
        assert restored.field_statistics == {"beds": {"min": 10, "max": 500}}
