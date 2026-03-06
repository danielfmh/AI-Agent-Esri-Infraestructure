"""Authentication manager for OAuth tokens and sessions.

Uses Redis (via StateBackend) for persistent session storage.
Key pattern: auth:{session_id}
"""

import hashlib
import hmac
import logging
import re
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from app.config import get_settings
from app.models.auth import (
    AuthenticatedSession,
    OAuthTokens,
    SelectedMap,
    WebMapInfo,
    WebMapLayer,
)
from app.services.state.factory import get_state_backend

logger = logging.getLogger(__name__)


def _strip_tab_suffix(raw_id: str) -> str:
    """Strip .tab-xxx suffix to get the base ID shared across tabs.

    Auth tokens are shared between tabs of the same user, so
    'session-abc.tab-x1' and 'session-abc.tab-y2' both resolve
    to the same auth key 'auth:session-abc'.
    """
    return re.sub(r"\.tab-[^.]+$", "", raw_id)


def _auth_key(session_id: str) -> str:
    return f"auth:{_strip_tab_suffix(session_id)}"


class AuthManager:
    """Manages OAuth tokens and authenticated sessions via Redis."""

    def __init__(self):
        self._client = httpx.AsyncClient(timeout=30.0, verify=get_settings().arcgis_verify_ssl)

    @property
    def _backend(self):
        return get_state_backend()

    def _ttl(self) -> timedelta:
        return timedelta(minutes=get_settings().session_ttl_minutes)

    # ---------- persistence helpers ----------

    async def _load(self, session_id: str) -> AuthenticatedSession | None:
        data = await self._backend.get(_auth_key(session_id))
        if data is None:
            return None
        try:
            return AuthenticatedSession.model_validate(data)
        except Exception:
            logger.warning(f"Corrupt auth session {session_id}, deleting")
            await self._backend.delete(_auth_key(session_id))
            return None

    async def _save(self, session: AuthenticatedSession) -> None:
        await self._backend.set(
            _auth_key(session.session_id),
            session.model_dump(mode="json"),
            ttl=self._ttl(),
        )

    # ---------- public API ----------

    async def store_tokens(
        self,
        session_id: str,
        access_token: str,
        refresh_token: str,
        expires_in: int,
        username: str,
        portal_url: str,
    ) -> AuthenticatedSession:
        """Store OAuth tokens for a session.

        If the session already exists, preserve the existing selected_map.
        The .tab-xxx suffix is stripped so tokens are shared across tabs.
        """
        # Normalize to base ID — auth is shared across tabs
        session_id = _strip_tab_suffix(session_id)

        expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)

        tokens = OAuthTokens(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_at=expires_at,
            username=username,
            portal_url=portal_url,
        )

        existing_session = await self._load(session_id)
        if existing_session:
            existing_session.tokens = tokens
            existing_session.last_activity = datetime.now(timezone.utc)
            await self._save(existing_session)
            logger.info(f"Updated tokens for existing session {session_id}, user: {username}")
            return existing_session

        session = AuthenticatedSession(
            session_id=session_id,
            tokens=tokens,
        )
        await self._save(session)
        logger.info(f"Stored tokens for session {session_id}, user: {username}")
        return session

    async def get_session(self, session_id: str) -> AuthenticatedSession | None:
        """Get authenticated session by ID."""
        return await self._load(session_id)

    async def get_valid_token(self, session_id: str) -> str | None:
        """Get a valid access token, refreshing if expired."""
        session = await self._load(session_id)
        if not session:
            return None

        if session.is_token_expired():
            logger.info(f"Token expired for session {session_id}, refreshing...")
            refreshed = await self.refresh_token(session_id)
            if not refreshed:
                logger.warning(f"Token refresh failed for session {session_id}")
                return None
            session = await self._load(session_id)
            if not session:
                return None

        return session.tokens.access_token

    async def refresh_token(self, session_id: str) -> bool:
        """Refresh an expired access token."""
        session = await self._load(session_id)
        if not session:
            return False

        settings = get_settings()
        portal_url = session.tokens.portal_url

        try:
            response = await self._client.post(
                f"{portal_url}/sharing/rest/oauth2/token",
                data={
                    "client_id": settings.arcgis_client_id,
                    "client_secret": settings.arcgis_client_secret,
                    "refresh_token": session.tokens.refresh_token,
                    "grant_type": "refresh_token",
                },
            )

            if response.status_code != 200:
                logger.error(f"Token refresh failed: {response.status_code}")
                return False

            data = response.json()

            if "error" in data:
                logger.error(f"Token refresh error: {data['error']}")
                return False

            session.tokens.access_token = data["access_token"]
            session.tokens.expires_at = datetime.now(timezone.utc) + timedelta(
                seconds=data.get("expires_in", 7200)
            )
            session.last_activity = datetime.now(timezone.utc)
            await self._save(session)

            logger.info(f"Token refreshed for session {session_id}")
            return True

        except Exception as e:
            logger.exception(f"Token refresh exception: {e}")
            return False

    async def get_user_maps(
        self, session_id: str, max_results: int = 100
    ) -> list[WebMapInfo]:
        """Get list of WebMaps owned by the authenticated user."""
        session = await self._load(session_id)
        if not session:
            logger.warning(f"No session found: {session_id}")
            return []

        token = await self.get_valid_token(session_id)
        if not token:
            return []

        portal_url = session.tokens.portal_url
        username = session.tokens.username

        try:
            search_url = f"{portal_url}/sharing/rest/search"
            response = await self._client.get(
                search_url,
                params={
                    "q": f'type:"Web Map" owner:{username}',
                    "token": token,
                    "f": "json",
                    "num": max_results,
                    "sortField": "modified",
                    "sortOrder": "desc",
                },
            )

            data = response.json()

            if "error" in data:
                logger.error(f"Search error: {data['error']}")
                return []

            results = data.get("results", [])
            maps = []

            for item in results:
                thumbnail = None
                if item.get("thumbnail"):
                    thumbnail = (
                        f"{portal_url}/sharing/rest/content/items/"
                        f"{item['id']}/info/{item['thumbnail']}?token={token}"
                    )

                maps.append(
                    WebMapInfo(
                        id=item["id"],
                        title=item.get("title", "Untitled"),
                        thumbnail=thumbnail,
                        owner=item.get("owner"),
                        created=item.get("created"),
                        modified=item.get("modified"),
                    )
                )

            logger.info(f"Found {len(maps)} WebMaps for user {username}")
            return maps

        except Exception as e:
            logger.exception(f"Error fetching user maps: {e}")
            return []

    async def get_map_layers(
        self, session_id: str, map_id: str
    ) -> list[WebMapLayer]:
        """Extract operational layers from a WebMap."""
        session = await self._load(session_id)
        if not session:
            return []

        token = await self.get_valid_token(session_id)
        if not token:
            return []

        portal_url = session.tokens.portal_url

        try:
            item_data_url = (
                f"{portal_url}/sharing/rest/content/items/{map_id}/data"
            )
            response = await self._client.get(
                item_data_url,
                params={"token": token, "f": "json"},
            )

            data = response.json()

            if "error" in data:
                logger.error(f"Error fetching map data: {data['error']}")
                return []

            operational_layers = data.get("operationalLayers", [])
            layers = []

            for layer in operational_layers:
                url = layer.get("url")
                if not url:
                    continue

                layers.append(
                    WebMapLayer(
                        id=layer.get("id", f"layer-{len(layers)}"),
                        title=layer.get("title", "Untitled Layer"),
                        url=url,
                        layer_type=layer.get("layerType", "ArcGISFeatureLayer"),
                        popup_info=layer.get("popupInfo"),
                        visible=layer.get("visibility", True),
                    )
                )

            logger.info(f"Extracted {len(layers)} layers from map {map_id}")
            return layers

        except Exception as e:
            logger.exception(f"Error extracting map layers: {e}")
            return []

    async def select_map(
        self, session_id: str, map_id: str, map_title: str
    ) -> SelectedMap | None:
        """Select a WebMap as the active context."""
        session = await self._load(session_id)
        if not session:
            logger.warning(f"No session found for {session_id} during map selection")
            return None

        layers = await self.get_map_layers(session_id, map_id)

        selected_map = SelectedMap(
            map_id=map_id,
            title=map_title,
            layers=layers,
        )

        session.selected_map = selected_map
        session.last_activity = datetime.now(timezone.utc)
        await self._save(session)

        logger.info(
            f"Selected map '{map_title}' ({map_id}) with {len(layers)} layers "
            f"for session {session_id}"
        )

        return selected_map

    async def get_selected_map(self, session_id: str) -> SelectedMap | None:
        """Get the currently selected map for a session."""
        session = await self._load(session_id)
        if not session:
            return None
        return session.selected_map

    async def get_available_layers(self, session_id: str) -> list[WebMapLayer]:
        """Get layers from the selected map."""
        session = await self._load(session_id)
        if not session or not session.selected_map:
            return []
        return session.selected_map.layers

    async def delete_session(self, session_id: str) -> None:
        """Remove a session."""
        await self._backend.delete(_auth_key(session_id))
        logger.info(f"Deleted session {session_id}")

    async def cleanup_expired_sessions(self, max_idle_minutes: int = 60) -> int:
        """Redis TTL handles expiration natively. This cleans up nothing but logs."""
        keys = await self._backend.keys("auth:*")
        logger.info(f"Active auth sessions in Redis: {len(keys)}")
        return 0

    async def close(self) -> None:
        """Close the HTTP client."""
        await self._client.aclose()
        logger.info("AuthManager HTTP client closed")

    def sign_session_id(self, session_id: str) -> str:
        """Sign a session ID with HMAC to prevent tampering."""
        settings = get_settings()
        signature = hmac.new(
            settings.session_signing_secret.encode(),
            session_id.encode(),
            hashlib.sha256
        ).hexdigest()
        return f"{session_id}.{signature}"

    def verify_session_id(self, signed_id: str) -> str | None:
        """Verify a signed session ID and extract the original.

        The signature is the last segment after the last dot (64 hex chars).
        This handles multi-dot IDs like ``session-123.tab-abc.a1b2c3...``.
        """
        if '.' not in signed_id:
            return None

        session_id, provided_signature = signed_id.rsplit('.', 1)

        # Signature must be exactly 64 hex characters (full SHA-256)
        if len(provided_signature) != 64:
            return None

        expected_signed = self.sign_session_id(session_id)
        expected_signature = expected_signed.rsplit('.', 1)[1]

        if hmac.compare_digest(provided_signature, expected_signature):
            return session_id
        return None


# Singleton instance
_auth_manager: AuthManager | None = None
_auth_manager_lock = threading.Lock()


def get_auth_manager() -> AuthManager:
    """Get the global AuthManager instance."""
    global _auth_manager
    if _auth_manager is None:
        with _auth_manager_lock:
            if _auth_manager is None:
                _auth_manager = AuthManager()
    return _auth_manager
