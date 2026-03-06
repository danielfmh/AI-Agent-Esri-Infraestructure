"""Authentication routes for ArcGIS OAuth.

Auth tokens are shared across tabs (auth_manager strips .tab- internally).
Map selection and registry are per-tab (use full session_id).
"""

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Header
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from app.config import get_settings
from app.services.arcgis import ArcGISAuthService
from app.services.auth_manager import get_auth_manager
from app.services.session_manager import get_session_manager

logger = logging.getLogger(__name__)
router = APIRouter()


def _verify_session_or_reject(raw_header: str) -> str:
    """Verify signed session ID. Raises 401 if invalid."""
    auth_mgr = get_auth_manager()
    verified = auth_mgr.verify_session_id(raw_header)
    if not verified:
        raise HTTPException(status_code=401, detail="Invalid or unsigned session ID")
    return verified


class RefreshTokenRequest(BaseModel):
    """Request body for token refresh."""
    refresh_token: str


class CreateSessionRequest(BaseModel):
    """Request body for creating an authenticated session."""
    access_token: str
    refresh_token: str
    expires_in: int
    username: str


@router.get("/arcgis/login")
async def arcgis_login() -> RedirectResponse:
    """Initiate OAuth login with ArcGIS Enterprise.

    Redirects user to ArcGIS portal for authentication.
    """
    settings = get_settings()

    if not settings.arcgis_portal_url or not settings.arcgis_client_id:
        raise HTTPException(
            status_code=500, detail="ArcGIS OAuth not configured"
        )

    auth_service = ArcGISAuthService(
        portal_url=settings.arcgis_portal_url,
        client_id=settings.arcgis_client_id,
        redirect_uri=settings.arcgis_redirect_uri,
    )

    auth_url = auth_service.get_authorization_url()
    return RedirectResponse(url=auth_url)


@router.get("/arcgis/callback")
async def arcgis_callback(
    code: str = Query(..., description="Authorization code from ArcGIS"),
) -> dict[str, Any]:
    """Handle OAuth callback from ArcGIS Enterprise.

    Exchanges authorization code for access token.
    """
    settings = get_settings()

    auth_service = ArcGISAuthService(
        portal_url=settings.arcgis_portal_url,
        client_id=settings.arcgis_client_id,
        redirect_uri=settings.arcgis_redirect_uri,
        client_secret=settings.arcgis_client_secret,
    )

    try:
        token_data = await auth_service.exchange_code(code)
        return {
            "success": True,
            "access_token": token_data.get("access_token"),
            "refresh_token": token_data.get("refresh_token"),
            "expires_in": token_data.get("expires_in"),
            "username": token_data.get("username"),
        }
    except Exception as e:
        logger.exception("Error exchanging OAuth code")
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/arcgis/refresh")
async def refresh_token(request: RefreshTokenRequest) -> dict[str, Any]:
    """Refresh an expired ArcGIS access token."""
    settings = get_settings()

    auth_service = ArcGISAuthService(
        portal_url=settings.arcgis_portal_url,
        client_id=settings.arcgis_client_id,
        redirect_uri=settings.arcgis_redirect_uri,
        client_secret=settings.arcgis_client_secret,
    )

    try:
        token_data = await auth_service.refresh_token(request.refresh_token)
        result: dict[str, Any] = {
            "success": True,
            "access_token": token_data.get("access_token"),
            "expires_in": token_data.get("expires_in"),
        }
        # Pass through rotated refresh token if the server provides one
        if token_data.get("refresh_token"):
            result["refresh_token"] = token_data["refresh_token"]
        return result
    except Exception as e:
        logger.exception("Error refreshing token")
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/arcgis/config")
async def get_oauth_config() -> dict[str, Any]:
    """Get OAuth configuration for frontend."""
    settings = get_settings()

    return {
        "portal_url": settings.arcgis_portal_url,
        "client_id": settings.arcgis_client_id,
        "redirect_uri": settings.arcgis_redirect_uri,
    }


@router.post("/arcgis/session")
async def create_session(
    request: CreateSessionRequest,
    x_session_id: str = Header(..., alias="X-Session-ID"),
) -> dict[str, Any]:
    """Create an authenticated session with OAuth tokens.

    auth_manager internally strips .tab- so tokens are shared across tabs.
    """
    settings = get_settings()
    auth_manager = get_auth_manager()

    try:
        session = await auth_manager.store_tokens(
            session_id=x_session_id,
            access_token=request.access_token,
            refresh_token=request.refresh_token,
            expires_in=request.expires_in,
            username=request.username,
            portal_url=settings.arcgis_portal_url,
        )

        signed_id = auth_manager.sign_session_id(session.session_id)

        return {
            "success": True,
            "session_id": signed_id,
            "username": request.username,
            "has_selected_map": session.has_selected_map(),
        }
    except Exception as e:
        logger.exception("Error creating session")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/arcgis/maps")
async def get_user_maps(
    x_session_id: str = Header(..., alias="X-Session-ID"),
) -> dict[str, Any]:
    """Get list of WebMaps owned by the authenticated user."""
    session_id = _verify_session_or_reject(x_session_id)
    auth_manager = get_auth_manager()

    session = await auth_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=401, detail="Session not found")

    try:
        maps = await auth_manager.get_user_maps(session_id)
        return {
            "success": True,
            "count": len(maps),
            "maps": [m.model_dump() for m in maps],
        }
    except Exception as e:
        logger.exception("Error fetching user maps")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/arcgis/maps/{map_id}/layers")
async def get_map_layers(
    map_id: str,
    x_session_id: str = Header(..., alias="X-Session-ID"),
) -> dict[str, Any]:
    """Get operational layers from a WebMap."""
    session_id = _verify_session_or_reject(x_session_id)
    auth_manager = get_auth_manager()

    session = await auth_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=401, detail="Session not found")

    try:
        layers = await auth_manager.get_map_layers(session_id, map_id)
        return {
            "success": True,
            "map_id": map_id,
            "count": len(layers),
            "layers": [layer.model_dump() for layer in layers],
        }
    except Exception as e:
        logger.exception("Error fetching map layers")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/arcgis/maps/{map_id}/select")
async def select_map(
    map_id: str,
    title: str = Query(..., description="WebMap title"),
    x_session_id: str = Header(..., alias="X-Session-ID"),
) -> dict[str, Any]:
    """Select a WebMap as the active context for queries.

    Map selection uses the full session_id (per-tab) for the registry,
    so each tab can work with a different map.
    """
    session_id = _verify_session_or_reject(x_session_id)
    auth_manager = get_auth_manager()

    session = await auth_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=401, detail="Session not found")

    try:
        selected_map = await auth_manager.select_map(
            session_id, map_id, title
        )

        if not selected_map:
            raise HTTPException(status_code=500, detail="Failed to select map")

        # Update the session_manager's dynamic registry with full session_id
        # so each tab has its own registry (can use different maps)
        session_manager = get_session_manager()
        layers_dict = [layer.model_dump() for layer in selected_map.layers]
        await session_manager.update_registry_from_map(session_id, layers_dict)
        logger.info(f"Updated session_manager registry with {len(layers_dict)} layers for {session_id}")

        return {
            "success": True,
            "map_id": selected_map.map_id,
            "title": selected_map.title,
            "layer_count": len(selected_map.layers),
            "layers": layers_dict,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Error selecting map")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/arcgis/session/status")
async def get_session_status(
    x_session_id: str = Header(..., alias="X-Session-ID"),
) -> dict[str, Any]:
    """Get current session status including selected map."""
    session_id = _verify_session_or_reject(x_session_id)
    auth_manager = get_auth_manager()

    session = await auth_manager.get_session(session_id)
    if not session:
        return {
            "authenticated": False,
            "has_selected_map": False,
        }

    return {
        "authenticated": True,
        "username": session.tokens.username,
        "token_expired": session.is_token_expired(),
        "has_selected_map": session.has_selected_map(),
        "selected_map": (
            {
                "id": session.selected_map.map_id,
                "title": session.selected_map.title,
                "layer_count": len(session.selected_map.layers),
            }
            if session.selected_map
            else None
        ),
    }


@router.delete("/arcgis/session")
async def delete_session(
    x_session_id: str = Header(..., alias="X-Session-ID"),
) -> dict[str, Any]:
    """Delete a session (logout)."""
    session_id = _verify_session_or_reject(x_session_id)
    auth_manager = get_auth_manager()
    await auth_manager.delete_session(session_id)

    return {"success": True, "message": "Session deleted"}
