"""Factory for state backend singleton."""

import logging
import threading

from app.config import get_settings
from .redis import RedisBackend

logger = logging.getLogger(__name__)

_backend: RedisBackend | None = None
_backend_lock = threading.Lock()


def get_state_backend() -> RedisBackend:
    """Get the global RedisBackend singleton.

    Creates the instance on first call using settings.redis_url.
    """
    global _backend
    if _backend is None:
        with _backend_lock:
            if _backend is None:
                settings = get_settings()
                _backend = RedisBackend(settings.redis_url)
                logger.info(f"RedisBackend initialized: {settings.redis_url}")
    return _backend
