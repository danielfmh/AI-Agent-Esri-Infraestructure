"""Tests for app/services/auth_manager.py — HMAC signing and session ID handling."""

import re
from unittest.mock import patch, MagicMock

import pytest

from app.services.auth_manager import AuthManager, _strip_tab_suffix


@pytest.fixture
def auth_manager():
    """AuthManager with a fixed signing secret."""
    manager = AuthManager()
    # Patch get_settings to provide a deterministic secret
    mock_settings = MagicMock()
    mock_settings.session_signing_secret = "test-secret-key-for-hmac"
    with patch("app.services.auth_manager.get_settings", return_value=mock_settings):
        yield manager


class TestSignSessionId:
    def test_produces_dot_separated(self, auth_manager):
        with patch("app.services.auth_manager.get_settings") as mock:
            mock.return_value.session_signing_secret = "test-secret-key-for-hmac"
            signed = auth_manager.sign_session_id("session-123")
        assert signed.startswith("session-123.")
        parts = signed.split(".")
        assert len(parts) == 2

    def test_signature_is_64_hex_chars(self, auth_manager):
        with patch("app.services.auth_manager.get_settings") as mock:
            mock.return_value.session_signing_secret = "test-secret-key-for-hmac"
            signed = auth_manager.sign_session_id("session-123")
        signature = signed.rsplit(".", 1)[1]
        assert len(signature) == 64
        assert re.match(r'^[0-9a-f]{64}$', signature)

    def test_round_trip(self, auth_manager):
        with patch("app.services.auth_manager.get_settings") as mock:
            mock.return_value.session_signing_secret = "test-secret-key-for-hmac"
            signed = auth_manager.sign_session_id("my-session")
            verified = auth_manager.verify_session_id(signed)
        assert verified == "my-session"

    def test_tampered_signature_rejected(self, auth_manager):
        with patch("app.services.auth_manager.get_settings") as mock:
            mock.return_value.session_signing_secret = "test-secret-key-for-hmac"
            result = auth_manager.verify_session_id("session-123." + "a" * 64)
        assert result is None

    def test_no_dot_rejected(self, auth_manager):
        with patch("app.services.auth_manager.get_settings") as mock:
            mock.return_value.session_signing_secret = "test-secret-key-for-hmac"
            result = auth_manager.verify_session_id("nosignature")
        assert result is None

    def test_wrong_length_signature_rejected(self, auth_manager):
        with patch("app.services.auth_manager.get_settings") as mock:
            mock.return_value.session_signing_secret = "test-secret-key-for-hmac"
            result = auth_manager.verify_session_id("session-123.tooshort")
        assert result is None


class TestStripTabSuffix:
    def test_with_tab_suffix(self):
        assert _strip_tab_suffix("session-123.tab-abc") == "session-123"

    def test_without_tab_suffix(self):
        assert _strip_tab_suffix("session-123") == "session-123"

    def test_multiple_dots_only_strips_tab(self):
        assert _strip_tab_suffix("a.b.tab-xyz") == "a.b"

    def test_dot_but_not_tab(self):
        assert _strip_tab_suffix("session.something") == "session.something"
