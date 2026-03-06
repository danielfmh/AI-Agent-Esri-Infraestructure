"""Agent API routes.

This module provides REST endpoints for agent interactions.
For streaming responses, use the WebSocket endpoint at /api/agent/stream.

Uses the A2A (Agent-to-Agent) architecture with OrchestratorAgent.
"""

import logging
from typing import Any

from fastapi import APIRouter, HTTPException

from app.a2a.agents import OrchestratorAgent
from app.config import get_settings
from app.models.schemas import AgentMessage
from app.services.llm import get_llm_provider
from app.services.session_facade import get_session_facade
from app.api.websocket import create_agent_registry

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/chat", response_model=dict[str, Any])
async def chat(message: AgentMessage) -> dict[str, Any]:
    """Process a chat message through the A2A agent pipeline.

    This is the synchronous REST endpoint. For streaming responses,
    use the WebSocket endpoint at /api/agent/stream.
    """
    facade = get_session_facade()

    try:
        # Get LLM singleton, Registry, and Orchestrator
        llm = get_llm_provider()
        registry = create_agent_registry(llm)
        orchestrator = OrchestratorAgent(llm, registry)

        # Get valid token with refresh if needed (use provided or from session)
        arcgis_token = message.arcgis_token or ""
        if not arcgis_token:
            arcgis_token = await facade.get_valid_token(message.session_id) or ""

        # Get session context for agents
        session_context = await facade.get_context_for_agents(message.session_id)

        # Add user message to history
        await facade.add_user_message(message.session_id, message.message)

        # Process with A2A Orchestrator
        result = await orchestrator.process_user_message(
            user_message=message.message,
            session_id=message.session_id,
            arcgis_token=arcgis_token,
            session_context=session_context,
        )

        # Store query result in session for context
        if result.get("geo_data"):
            geo_data = result["geo_data"]
            await facade.store_query_result(
                session_id=message.session_id,
                layer_type=geo_data.get("layer_type", ""),
                feature_count=geo_data.get("count", 0),
                definition_expression=geo_data.get("definition_expression", "1=1"),
                field_statistics=geo_data.get("field_statistics"),
            )

        # Add assistant response to history
        narration = result.get("narration_text", "")
        if narration:
            layer_affected = None
            for action in result.get("actions", []):
                if action.get("type") == "add_feature_layer":
                    layer_affected = action.get("payload", {}).get("layer_type")
                    break

            await facade.add_assistant_message(
                session_id=message.session_id,
                content=narration,
                intent=result.get("intent"),
                layer_affected=layer_affected,
            )

        return {
            "success": not result.get("error"),
            "narration": narration,
            "actions": result.get("actions", []),
            "data": result.get("geo_data"),
            "visualization": result.get("visualization_config"),
            "clarification": result.get("clarification"),
            "error": result.get("error"),
        }

    except Exception as e:
        logger.exception("Error processing chat message")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/status")
async def agent_status() -> dict[str, Any]:
    """Get agent system status."""
    settings = get_settings()

    return {
        "architecture": "a2a",
        "llm_provider": settings.llm_provider,
        "azure_configured": bool(settings.azure_openai_api_key),
        "arcgis_configured": bool(settings.arcgis_portal_url),
    }
