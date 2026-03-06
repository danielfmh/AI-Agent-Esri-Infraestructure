"""WebSocket handler for streaming agent responses.

Uses A2A architecture with LangGraph orchestration. All session/auth
operations are async (Redis-backed via SessionFacade).

## WebSocket Protocol

Events sent to frontend:
- "connected", "processing", "narration", "action", "data",
  "visualization", "clarification", "error", "complete"

Events received from frontend:
- Initial: {"session_id": "..."}
- Message: {"message": "...", "arcgis_token": "..."}
- Ping: {"type": "ping"}
- Sync events: {"type": "sync_*", "payload": {...}}
- Clarification response: {"type": "clarification_response", "payload": {...}}
"""

import asyncio
import json
import logging
import time
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.services.llm import get_llm_provider
from app.services.llm.base import LLMProvider
from app.services.session_facade import SessionFacade, get_session_facade
from app.services.auth_manager import get_auth_manager
from app.a2a.agents import OrchestratorAgent, ExecutorAgent, VisualizerAgent, SpatialAnalystAgent
from app.a2a.agents.orchestrator import _extract_result
from app.a2a.registry import AgentRegistry, AgentDescriptor

logger = logging.getLogger(__name__)
router = APIRouter()

class _RateLimiter:
    """Simple per-session rate limiter for WebSocket messages."""

    def __init__(self, max_messages: int = 10, window_seconds: float = 5.0):
        self._max = max_messages
        self._window = window_seconds
        self._timestamps: dict[str, list[float]] = {}

    def allow(self, session_id: str) -> bool:
        """Return True if the session is within rate limits."""
        now = time.monotonic()
        stamps = self._timestamps.setdefault(session_id, [])
        # Prune old timestamps
        cutoff = now - self._window
        stamps[:] = [t for t in stamps if t > cutoff]
        if len(stamps) >= self._max:
            return False
        stamps.append(now)
        return True

    def remove(self, session_id: str) -> None:
        self._timestamps.pop(session_id, None)


class ConnectionManager:
    """Manage WebSocket connections (per-process, asyncio-safe)."""

    def __init__(self):
        self.active_connections: dict[str, WebSocket] = {}
        self._lock = asyncio.Lock()
        self._msg_locks: dict[str, asyncio.Lock] = {}
        self.rate_limiter = _RateLimiter()

    async def connect(self, websocket: WebSocket, session_id: str):
        async with self._lock:
            self.active_connections[session_id] = websocket
        logger.info(f"WebSocket connected: {session_id}")

    async def get_message_lock(self, session_id: str) -> asyncio.Lock:
        """Get per-session lock to serialize pipeline execution."""
        async with self._lock:
            if session_id not in self._msg_locks:
                self._msg_locks[session_id] = asyncio.Lock()
            return self._msg_locks[session_id]

    async def disconnect(self, session_id: str):
        async with self._lock:
            self.active_connections.pop(session_id, None)
        self._msg_locks.pop(session_id, None)
        self.rate_limiter.remove(session_id)
        logger.info(f"WebSocket disconnected: {session_id}")

    async def send_event(
        self, session_id: str, event_type: str, payload: dict[str, Any]
    ):
        ws = self.active_connections.get(session_id)
        if ws:
            try:
                await ws.send_json(
                    {
                        "type": event_type,
                        "payload": payload,
                        "timestamp": time.time(),
                    }
                )
            except (RuntimeError, WebSocketDisconnect):
                await self.disconnect(session_id)


manager = ConnectionManager()


def create_agent_registry(llm: LLMProvider) -> AgentRegistry:
    """Create and populate the agent registry."""
    registry = AgentRegistry()

    registry.register(
        ExecutorAgent(llm),
        AgentDescriptor(
            name="executor",
            description="Ejecuta queries ArcGIS. Decide WHERE clause, ORDER BY, límites, estadísticas.",
            capabilities=["query", "statistics", "group_by", "spatial_query"],
            input_keys=[],
            output_keys=["geo_data"],
        ),
    )
    registry.register(
        VisualizerAgent(llm),
        AgentDescriptor(
            name="visualizer",
            description="Decide colores, símbolos, zoom, renderer. Crea configuración visual.",
            capabilities=["visualization", "camera", "spotlight", "symbology"],
            input_keys=["geo_data"],
            output_keys=["visualization_config", "actions"],
        ),
    )

    registry.register(
        SpatialAnalystAgent(llm),
        AgentDescriptor(
            name="spatial_analyst",
            description="Realiza análisis espacial avanzado: buffers, overlays, proximidad, clustering, hot spots, densidad, drive time, enriquecimiento.",
            capabilities=["buffer", "overlay", "proximity", "clustering", "hotspots", "density", "drive_time", "enrich", "join", "dissolve", "aggregate", "nearest"],
            input_keys=["geo_data"],
            output_keys=["analysis_result", "geo_data"],
            retry_on_error=True,
        ),
    )

    registry.add_alias("consultor", "executor")
    registry.add_alias("visualizador", "visualizer")
    registry.add_alias("analista_espacial", "spatial_analyst")

    return registry


@router.websocket("/agent/stream")
async def agent_stream(websocket: WebSocket):
    """WebSocket endpoint for streaming agent responses."""
    session_id = None

    try:
        await websocket.accept()
        init_data = await websocket.receive_json()
        raw_session_id = init_data.get("session_id", "")

        # Verify HMAC signature — reject unsigned/tampered session IDs
        auth_mgr = get_auth_manager()
        verified = auth_mgr.verify_session_id(raw_session_id)
        if not verified:
            await websocket.send_json({
                "type": "error",
                "payload": {"message": "Invalid or unsigned session ID"},
                "timestamp": time.time(),
            })
            await websocket.close(code=4001, reason="Invalid session signature")
            return
        session_id = verified

        # Full session_id (with .tab-*) is used everywhere:
        # - ConnectionManager: per-tab isolation
        # - SessionManager: per-tab conversation, registry, layers
        # - MemoryStore: per-tab agent memory
        # auth_manager internally strips .tab- so tokens are shared across tabs.
        await manager.connect(websocket, session_id)

        await websocket.send_json(
            {
                "type": "connected",
                "payload": {"session_id": session_id, "architecture": "a2a"},
                "timestamp": time.time(),
            }
        )

        # Initialize LLM, Registry, and Orchestrator
        llm = get_llm_provider()
        registry = create_agent_registry(llm)
        orchestrator = OrchestratorAgent(llm, registry)

        facade = get_session_facade()

        logger.info("A2A Orchestrator initialized")

        # Sentinel that signals the reader died (disconnect)
        _DISCONNECT_SENTINEL = {"_disconnected": True}

        # Message queue for incoming messages while pipeline is running
        msg_queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

        async def _read_loop():
            """Read messages from WebSocket, handle pings/sync inline,
            put actionable messages (chat, clarification) in the queue."""
            try:
                while True:
                    data = await websocket.receive_json()
                    msg_type = data.get("type", "")

                    if msg_type == "ping":
                        await websocket.send_json({
                            "type": "pong",
                            "timestamp": time.time(),
                        })
                        continue

                    if msg_type.startswith("sync_"):
                        await handle_sync_event(facade, session_id, data)
                        continue

                    # Rate limiting (except pings already handled)
                    if not manager.rate_limiter.allow(session_id):
                        await _safe_ws_send(websocket, {
                            "type": "error",
                            "payload": {"message": "Rate limit exceeded. Please wait a moment."},
                            "timestamp": time.time(),
                        })
                        continue

                    await msg_queue.put(data)
            except (WebSocketDisconnect, RuntimeError):
                # Connection died — wake up the processing loop so it can exit
                await msg_queue.put(_DISCONNECT_SENTINEL)

        # Start the reader as a background task so pings are always handled
        reader_task = asyncio.create_task(_read_loop())

        # Main processing loop — pulls actionable messages from the queue
        try:
            while True:
                # Wait for an actionable message (chat or clarification)
                data = await msg_queue.get()

                # Reader died — exit cleanly
                if data is _DISCONNECT_SENTINEL:
                    logger.debug(f"WebSocket disconnected (reader): {session_id}")
                    break

                msg_type = data.get("type", "")
                message = ""
                arcgis_token = data.get("arcgis_token", "")

                if msg_type == "clarification_response":
                    clar_payload = data.get("payload", {})
                    answer = clar_payload.get("answer", "")
                    original_question = clar_payload.get("original_question", "")
                    logger.info(f"Clarification response: {answer}")
                    if not answer:
                        continue
                    message = f"{original_question} - respuesta del usuario: {answer}"
                else:
                    message = data.get("message", "")

                if not message:
                    continue

                logger.info(f"Processing message: {message[:50]}...")

                await _safe_ws_send(websocket, {
                    "type": "processing",
                    "payload": {"message": "Procesando tu solicitud..."},
                    "timestamp": time.time(),
                })

                if not arcgis_token:
                    arcgis_token = await facade.get_valid_token(session_id) or ""

                session_context = await facade.get_context_for_agents(session_id)

                if msg_type != "clarification_response":
                    await facade.add_user_message(session_id, message)

                async with (await manager.get_message_lock(session_id)):
                    result = await process_message(
                        orchestrator, websocket, message, session_id,
                        arcgis_token, session_context, facade
                    )

                await _safe_ws_send(websocket, {
                    "type": "complete",
                    "payload": {"success": not result.get("error")},
                    "timestamp": time.time(),
                })

        except asyncio.CancelledError:
            pass
        finally:
            reader_task.cancel()
            try:
                await reader_task
            except (asyncio.CancelledError, Exception):
                pass

    except WebSocketDisconnect:
        logger.debug(f"WebSocket disconnected: {session_id}")
    except RuntimeError as e:
        if "not connected" in str(e) or "close message" in str(e):
            logger.debug(f"WebSocket closed (RuntimeError): {e}")
        else:
            logger.exception("WebSocket RuntimeError")
    except Exception as e:
        logger.exception("WebSocket error")
        try:
            await websocket.send_json(
                {
                    "type": "error",
                    "payload": {"message": str(e)},
                    "timestamp": time.time(),
                }
            )
            await websocket.send_json(
                {
                    "type": "complete",
                    "payload": {"success": False, "error": str(e)},
                    "timestamp": time.time(),
                }
            )
        except (RuntimeError, WebSocketDisconnect):
            logger.debug("WebSocket already closed, cannot send final error")
        except Exception:
            logger.warning("Failed to send error to disconnected WebSocket", exc_info=True)
    finally:
        if session_id:
            await manager.disconnect(session_id)


async def _safe_ws_send(websocket: WebSocket, data: dict[str, Any]) -> bool:
    """Send JSON via WebSocket, returning False if the connection is dead."""
    try:
        await websocket.send_json(data)
        return True
    except (RuntimeError, WebSocketDisconnect):
        return False


async def process_message(
    orchestrator: OrchestratorAgent,
    websocket: WebSocket,
    message: str,
    session_id: str,
    arcgis_token: str,
    session_context: dict[str, Any],
    facade: SessionFacade,
) -> dict[str, Any]:
    """Process a user message using the A2A Orchestrator with LangGraph streaming."""
    final_state: dict[str, Any] = {}
    ws_alive = True

    try:
        async for mode, data in orchestrator.process_user_message_stream(
            user_message=message,
            session_id=session_id,
            arcgis_token=arcgis_token,
            session_context=session_context,
        ):
            if mode == "custom" and isinstance(data, dict) and data.get("type"):
                if ws_alive:
                    sent = await _safe_ws_send(websocket, {
                        "type": data["type"],
                        "payload": {k: v for k, v in data.items() if k != "type"},
                        "timestamp": time.time(),
                    })
                    if not sent:
                        logger.debug("WebSocket closed during stream, will still finish pipeline")
                        ws_alive = False
            elif mode == "values" and isinstance(data, dict):
                final_state = data

    except Exception as e:
        logger.exception(f"Error during graph streaming: {e}")
        return {"error": str(e), "narration_text": "Lo siento, ocurrió un error."}

    result = _extract_result(final_state)

    # --- Send results to frontend (skip if WebSocket died) ---

    if result.get("clarification") and ws_alive:
        ws_alive = await _safe_ws_send(websocket, {
            "type": "clarification",
            "payload": result["clarification"],
            "timestamp": time.time(),
        })
        if ws_alive:
            return result

    if result.get("narration_text") and ws_alive:
        ws_alive = await _safe_ws_send(websocket, {
            "type": "narration",
            "payload": {"text": result["narration_text"]},
            "timestamp": time.time(),
        })

    for action in result.get("actions", []):
        if not ws_alive:
            break
        ws_alive = await _safe_ws_send(websocket, {
            "type": "action",
            "payload": action,
            "timestamp": time.time(),
        })

    if result.get("visualization_config") and ws_alive:
        ws_alive = await _safe_ws_send(websocket, {
            "type": "visualization",
            "payload": result["visualization_config"],
            "timestamp": time.time(),
        })

    if result.get("geo_data"):
        geo_data = result["geo_data"]
        data_summary: dict[str, Any] = {
            "count": geo_data.get("count", geo_data.get("total_count", 0)),
            "service": geo_data.get("service", ""),
            "layer_type": geo_data.get("layer_type", ""),
            "pagination": geo_data.get("pagination", {}),
        }
        if result.get("confidence_data"):
            data_summary["confidence"] = result["confidence_data"]
        if ws_alive:
            ws_alive = await _safe_ws_send(websocket, {
                "type": "data",
                "payload": data_summary,
                "timestamp": time.time(),
            })

        # Always persist to session (even if WebSocket died)
        await facade.store_query_result(
            session_id=session_id,
            layer_type=geo_data.get("layer_type", ""),
            feature_count=geo_data.get("count", geo_data.get("total_count", 0)),
            definition_expression=geo_data.get("definition_expression", "1=1"),
            field_statistics=geo_data.get("field_statistics"),
        )

    # Always persist narration to session (even if WebSocket died)
    narration = result.get("narration_text", "")
    if narration:
        layer_affected = None
        for action in result.get("actions", []):
            if action.get("type") == "add_feature_layer":
                layer_affected = action.get("payload", {}).get("layer_type")
                break

        await facade.add_assistant_message(
            session_id=session_id,
            content=narration,
            intent=result.get("intent"),
            layer_affected=layer_affected,
        )

    if not ws_alive:
        logger.warning(
            f"WebSocket died during processing for session {session_id}. "
            f"Pipeline completed but results could not be delivered."
        )

    return result


async def handle_sync_event(
    facade: SessionFacade,
    session_id: str,
    data: dict[str, Any],
) -> None:
    """Handle sync events from the frontend to update session state."""
    event_type = data.get("type", "")
    payload = data.get("payload", {})

    logger.debug(f"Handling sync event: {event_type} for session {session_id}")

    if event_type == "sync_map_view":
        center = payload.get("center")
        if center and len(center) >= 2:
            await facade.update_map_view(
                session_id,
                center=(center[0], center[1]),
                zoom=payload.get("zoom"),
                tilt=payload.get("tilt"),
                heading=payload.get("heading"),
            )

    elif event_type == "sync_layer_added":
        layer_id = payload.get("layer_id")
        if layer_id:
            await facade.update_layer(
                session_id,
                layer_id=layer_id,
                layer_title=payload.get("layer_title", ""),
                service_url=payload.get("service_url", ""),
                definition_expression=payload.get("definition_expression", "1=1"),
                renderer_type=payload.get("renderer_type"),
                visible=payload.get("visible", True),
            )
            await facade.set_selected_layer(session_id, layer_id)

    elif event_type == "sync_layer_selected":
        layer_id = payload.get("layer_id")
        await facade.set_selected_layer(session_id, layer_id)

    elif event_type == "sync_layer_removed":
        layer_id = payload.get("layer_id")
        if layer_id:
            await facade.remove_layer(session_id, layer_id)

    elif event_type == "sync_layer_updated":
        layer_id = payload.get("layer_id")
        if layer_id:
            updates = {}
            if "definition_expression" in payload:
                updates["definition_expression"] = payload["definition_expression"]
            if "visible" in payload:
                updates["visible"] = payload["visible"]
            if "renderer_type" in payload:
                updates["renderer_type"] = payload["renderer_type"]

            if updates:
                await facade.update_layer(session_id, layer_id, **updates)

    elif event_type == "sync_layers_cleared":
        await facade.clear_layers(session_id)
