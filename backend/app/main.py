"""Main FastAPI application entry point."""

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import agent, auth, config
from app.api.websocket import router as websocket_router
from app.config import get_settings
from app.core.logging import set_correlation_id, generate_correlation_id, setup_logging
from app.services.auth_manager import get_auth_manager
from app.services.state.factory import get_state_backend

logger = logging.getLogger(__name__)


async def _periodic_cleanup(interval_seconds: int = 300) -> None:
    """Background task that cleans up local caches every `interval_seconds`."""
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            from app.services.session_facade import get_session_facade
            facade = get_session_facade()
            cleaned = await facade.cleanup_expired_sessions()
            if cleaned:
                logger.info(f"Periodic cleanup: removed {cleaned} stale caches")
        except Exception:
            logger.exception("Error in periodic cleanup")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler."""
    settings = get_settings()
    setup_logging(debug=settings.debug)
    logger.info(f"Starting {settings.app_name} v{settings.app_version}")

    # Verify Redis connection
    backend = get_state_backend()
    redis_ok = await backend.health_check()
    if redis_ok:
        logger.info("Redis connection verified")
    else:
        logger.error("Redis connection FAILED — sessions will not persist")

    # Start periodic cleanup background task
    cleanup_task = asyncio.create_task(_periodic_cleanup())

    yield

    # Cleanup
    logger.info("Shutting down application")
    cleanup_task.cancel()
    try:
        await cleanup_task
    except asyncio.CancelledError:
        pass

    auth_manager = get_auth_manager()
    await auth_manager.close()
    await backend.close()


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    settings = get_settings()

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="Agente de IA Geoespacial con ArcGIS",
        lifespan=lifespan,
    )

    # Configure CORS
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-Session-ID", "X-Correlation-ID", "Authorization"],
    )

    # Correlation ID middleware for request tracing
    @app.middleware("http")
    async def add_correlation_id(request: Request, call_next):
        """Add correlation ID to each request for tracing."""
        cid = request.headers.get('X-Correlation-ID') or generate_correlation_id()
        set_correlation_id(cid)
        response = await call_next(request)
        response.headers['X-Correlation-ID'] = cid
        return response

    # Include routers
    app.include_router(agent.router, prefix="/api/agent", tags=["Agent"])
    app.include_router(auth.router, prefix="/api/auth", tags=["Auth"])
    app.include_router(config.router, prefix="/api/config", tags=["Config"])
    app.include_router(websocket_router, prefix="/api", tags=["WebSocket"])

    @app.get("/health")
    async def health_check():
        """Health check endpoint with Redis status.

        Returns HTTP 503 when Redis is down so load balancers
        can route traffic away from degraded instances.
        """
        from fastapi.responses import JSONResponse

        backend = get_state_backend()
        redis_healthy = await backend.health_check()
        payload = {
            "status": "healthy" if redis_healthy else "degraded",
            "app": settings.app_name,
            "version": settings.app_version,
            "redis": "healthy" if redis_healthy else "unhealthy",
        }
        if not redis_healthy:
            return JSONResponse(status_code=503, content=payload)
        return payload

    @app.get("/health/sessions")
    async def session_health():
        """Session health endpoint — counts keys by type in Redis."""
        backend = get_state_backend()
        auth_keys = await backend.keys("auth:*")
        session_keys = await backend.keys("session:*")
        memory_keys = await backend.keys("memory:*")
        metacache_keys = await backend.keys("metacache:*")
        return {
            "auth_sessions": len(auth_keys),
            "session_states": len(session_keys),
            "memory_stores": len(memory_keys),
            "metadata_caches": len(metacache_keys),
        }

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.debug,
    )
