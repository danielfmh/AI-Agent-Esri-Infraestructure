"""State backend protocol definition."""

from datetime import timedelta
from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class StateBackend(Protocol):
    """Protocol for state persistence backends.

    All methods are async. Implementations must handle JSON-serializable
    values (dict, list, str, int, float, bool, None).
    """

    async def get(self, key: str) -> dict[str, Any] | None:
        """Get a value by key. Returns None if not found or expired."""
        ...

    async def set(
        self, key: str, value: dict[str, Any], ttl: timedelta | None = None
    ) -> None:
        """Set a value with optional TTL."""
        ...

    async def delete(self, key: str) -> None:
        """Delete a key."""
        ...

    async def exists(self, key: str) -> bool:
        """Check if a key exists."""
        ...

    async def keys(self, pattern: str) -> list[str]:
        """List keys matching a pattern (e.g. 'auth:*')."""
        ...

    async def touch(self, key: str, ttl: timedelta) -> None:
        """Reset TTL on an existing key without changing value."""
        ...

    async def close(self) -> None:
        """Close the backend connection."""
        ...

    async def health_check(self) -> bool:
        """Return True if backend is reachable and healthy."""
        ...
