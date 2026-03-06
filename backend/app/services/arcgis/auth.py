"""ArcGIS Enterprise OAuth authentication service."""

import logging
from typing import Any
from urllib.parse import urlencode

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)


class ArcGISAuthService:
    """Handle OAuth authentication with ArcGIS Enterprise."""

    def __init__(
        self,
        portal_url: str,
        client_id: str,
        redirect_uri: str,
        client_secret: str | None = None,
    ):
        """Initialize the auth service.

        Args:
            portal_url: Base URL of ArcGIS Portal (e.g., https://portal.domain.com/portal)
            client_id: OAuth client ID
            redirect_uri: OAuth redirect URI
            client_secret: OAuth client secret (optional for public apps)
        """
        self.portal_url = portal_url.rstrip("/")
        self.client_id = client_id
        self.redirect_uri = redirect_uri
        self.client_secret = client_secret

        self.authorize_url = f"{self.portal_url}/sharing/rest/oauth2/authorize"
        self.token_url = f"{self.portal_url}/sharing/rest/oauth2/token"

        self.client = httpx.AsyncClient(timeout=30.0, verify=get_settings().arcgis_verify_ssl)

    def get_authorization_url(self, state: str | None = None) -> str:
        """Generate the OAuth authorization URL.

        Args:
            state: Optional state parameter for CSRF protection

        Returns:
            Authorization URL to redirect user to
        """
        params = {
            "client_id": self.client_id,
            "response_type": "code",
            "redirect_uri": self.redirect_uri,
        }

        if state:
            params["state"] = state

        return f"{self.authorize_url}?{urlencode(params)}"

    async def exchange_code(self, code: str) -> dict[str, Any]:
        """Exchange authorization code for access token.

        Args:
            code: Authorization code from callback

        Returns:
            Token response with access_token, refresh_token, expires_in
        """
        data = {
            "client_id": self.client_id,
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self.redirect_uri,
        }

        if self.client_secret:
            data["client_secret"] = self.client_secret

        response = await self.client.post(
            self.token_url,
            data=data,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )

        response.raise_for_status()
        token_data = response.json()

        if "error" in token_data:
            raise ValueError(
                f"OAuth error: {token_data.get('error_description', token_data['error'])}"
            )

        logger.info("Successfully exchanged OAuth code for token")
        return token_data

    async def refresh_token(self, refresh_token: str) -> dict[str, Any]:
        """Refresh an access token.

        Args:
            refresh_token: The refresh token

        Returns:
            New token response
        """
        data = {
            "client_id": self.client_id,
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        }

        if self.client_secret:
            data["client_secret"] = self.client_secret

        response = await self.client.post(
            self.token_url,
            data=data,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )

        response.raise_for_status()
        token_data = response.json()

        if "error" in token_data:
            raise ValueError(
                f"OAuth error: {token_data.get('error_description', token_data['error'])}"
            )

        logger.info("Successfully refreshed OAuth token")
        return token_data

    async def validate_token(self, access_token: str) -> dict[str, Any]:
        """Validate an access token and get user info.

        Args:
            access_token: The access token to validate

        Returns:
            User information if token is valid
        """
        url = f"{self.portal_url}/sharing/rest/community/self"
        params = {"token": access_token, "f": "json"}

        response = await self.client.get(url, params=params)
        response.raise_for_status()
        data = response.json()

        if "error" in data:
            raise ValueError(f"Token validation failed: {data['error']['message']}")

        return data

    async def close(self):
        """Close the HTTP client."""
        await self.client.aclose()
