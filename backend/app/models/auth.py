"""Authentication models for ArcGIS OAuth and session management."""

from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field


class OAuthTokens(BaseModel):
    """OAuth tokens from ArcGIS Enterprise authentication."""

    access_token: str = Field(..., description="OAuth access token")
    refresh_token: str = Field(..., description="OAuth refresh token")
    expires_at: datetime = Field(..., description="Token expiration time")
    username: str = Field(..., description="Authenticated username")
    portal_url: str = Field(..., description="ArcGIS Portal URL")


class WebMapLayer(BaseModel):
    """Layer extracted from a WebMap."""

    id: str = Field(..., description="Layer ID")
    title: str = Field(..., description="Layer display title")
    url: str = Field(..., description="Service URL")
    layer_type: str = Field(
        "ArcGISFeatureLayer", description="Layer type from WebMap"
    )
    popup_info: dict[str, Any] | None = Field(
        None, description="Popup configuration"
    )
    visible: bool = Field(True, description="Initial visibility")


class SelectedMap(BaseModel):
    """WebMap selected by the user as context."""

    map_id: str = Field(..., description="WebMap item ID")
    title: str = Field(..., description="WebMap title")
    layers: list[WebMapLayer] = Field(
        default_factory=list, description="Layers extracted from WebMap"
    )


class WebMapInfo(BaseModel):
    """Basic WebMap info for selection UI."""

    id: str = Field(..., description="WebMap item ID")
    title: str = Field(..., description="WebMap title")
    thumbnail: str | None = Field(None, description="Thumbnail URL")
    owner: str | None = Field(None, description="Owner username")
    created: int | None = Field(None, description="Creation timestamp")
    modified: int | None = Field(None, description="Last modified timestamp")


class AuthenticatedSession(BaseModel):
    """Complete authenticated session with tokens and selected map."""

    session_id: str = Field(..., description="Session identifier")
    tokens: OAuthTokens = Field(..., description="OAuth tokens")
    selected_map: SelectedMap | None = Field(
        None, description="Currently selected WebMap"
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc), description="Session creation time"
    )
    last_activity: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc), description="Last activity time"
    )

    def is_token_expired(self) -> bool:
        """Check if the access token has expired."""
        return datetime.now(timezone.utc) >= self.tokens.expires_at

    def has_selected_map(self) -> bool:
        """Check if a map has been selected."""
        return self.selected_map is not None

    def get_layer_urls(self) -> list[str]:
        """Get list of service URLs from the selected map."""
        if not self.selected_map:
            return []
        return [layer.url for layer in self.selected_map.layers]
