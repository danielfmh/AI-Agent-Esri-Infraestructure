"""Redis-backed state backend."""

import json
import logging
from datetime import timedelta
from typing import Any

import redis.asyncio as aioredis

logger = logging.getLogger(__name__)

KEY_PREFIX = "agente:"


class RedisBackend:
    """Redis implementation of StateBackend.

    Uses JSON serialization and native Redis TTL for expiration.
    All keys are prefixed with 'agente:' to avoid collisions.
    """

    def __init__(self, redis_url: str):
        self._redis: aioredis.Redis = aioredis.from_url(
            redis_url,
            decode_responses=True,
        )

    def _key(self, key: str) -> str:
        """Prefix a key."""
        return f"{KEY_PREFIX}{key}"

    async def get(self, key: str) -> dict[str, Any] | None:
        raw = await self._redis.get(self._key(key))
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            logger.warning(f"Corrupt value for key {key}, deleting")
            await self.delete(key)
            return None

    async def set(
        self, key: str, value: dict[str, Any], ttl: timedelta | None = None
    ) -> None:
        raw = json.dumps(value, default=str)
        if ttl:
            await self._redis.setex(self._key(key), int(ttl.total_seconds()), raw)
        else:
            await self._redis.set(self._key(key), raw)

    async def delete(self, key: str) -> None:
        await self._redis.delete(self._key(key))

    async def exists(self, key: str) -> bool:
        return bool(await self._redis.exists(self._key(key)))

    async def keys(self, pattern: str) -> list[str]:
        full_pattern = self._key(pattern)
        raw_keys = await self._redis.keys(full_pattern)
        prefix_len = len(KEY_PREFIX)
        return [k[prefix_len:] for k in raw_keys]

    async def touch(self, key: str, ttl: timedelta) -> None:
        await self._redis.expire(self._key(key), int(ttl.total_seconds()))

    async def close(self) -> None:
        await self._redis.aclose()
        logger.info("Redis connection closed")

    async def acquire_lock(self, name: str, timeout: float = 10.0) -> bool:
        """Acquire a distributed lock via Redis SETNX.

        Args:
            name: Lock name (will be prefixed with 'lock:')
            timeout: Lock auto-expiry in seconds (prevents deadlocks)

        Returns:
            True if lock acquired, False otherwise
        """
        return bool(
            await self._redis.set(
                self._key(f"lock:{name}"), "1", nx=True, ex=int(timeout)
            )
        )

    async def release_lock(self, name: str) -> None:
        """Release a distributed lock."""
        await self._redis.delete(self._key(f"lock:{name}"))

    async def health_check(self) -> bool:
        try:
            return await self._redis.ping()
        except Exception:
            return False
