"""Utilidades de retry para operaciones asíncronas.

Proporciona decoradores para reintentar automáticamente operaciones
que pueden fallar debido a errores transitorios (red, timeouts, etc.).
"""

import asyncio
import logging
from functools import wraps
from typing import Any, Callable, TypeVar, ParamSpec

import httpx

logger = logging.getLogger(__name__)

P = ParamSpec("P")
T = TypeVar("T")


def async_retry(
    max_attempts: int = 3,
    delay: float = 1.0,
    backoff_multiplier: float = 2.0,
    exceptions: tuple = (httpx.HTTPError, httpx.TimeoutException),
) -> Callable[[Callable[P, T]], Callable[P, T]]:
    """Decorador para reintentar operaciones asíncronas en caso de fallo.

    Implementa exponential backoff para evitar sobrecarga del servidor.

    Args:
        max_attempts: Número máximo de intentos
        delay: Delay inicial entre reintentos (segundos)
        backoff_multiplier: Multiplicador del delay en cada reintento
        exceptions: Tuple de excepciones a capturar para reintento

    Returns:
        Función decorada con lógica de retry

    Example:
        >>> @async_retry(max_attempts=3, exceptions=(httpx.HTTPError,))
        ... async def fetch_data(url: str):
        ...     async with httpx.AsyncClient() as client:
        ...         return await client.get(url)
    """
    def decorator(func: Callable[P, T]) -> Callable[P, T]:
        @wraps(func)
        async def wrapper(*args: P.args, **kwargs: P.kwargs) -> T:
            last_exception: Exception | None = None
            current_delay = delay

            for attempt in range(1, max_attempts + 1):
                try:
                    return await func(*args, **kwargs)
                except exceptions as e:
                    last_exception = e
                    if attempt < max_attempts:
                        logger.warning(
                            f"{func.__name__} failed (attempt {attempt}/{max_attempts}): {e}. "
                            f"Retrying in {current_delay:.1f}s..."
                        )
                        await asyncio.sleep(current_delay)
                        current_delay *= backoff_multiplier
                    else:
                        logger.error(
                            f"{func.__name__} failed after {max_attempts} attempts: {e}"
                        )

            # Si llegamos aquí, agotamos todos los intentos
            if last_exception:
                raise last_exception
            # Esto no debería pasar, pero por seguridad
            raise RuntimeError(f"{func.__name__} failed without exception")

        return wrapper
    return decorator


def retry_on_http_error(
    max_attempts: int = 3,
    delay: float = 1.0,
) -> Callable[[Callable[P, T]], Callable[P, T]]:
    """Decorador simplificado para reintentar en errores HTTP.

    Versión más simple de async_retry específica para errores HTTP.

    Args:
        max_attempts: Número máximo de intentos
        delay: Delay entre reintentos (segundos)

    Returns:
        Función decorada con lógica de retry
    """
    return async_retry(
        max_attempts=max_attempts,
        delay=delay,
        backoff_multiplier=1.5,
        exceptions=(httpx.HTTPError, httpx.TimeoutException, httpx.ConnectError),
    )


class RetryContext:
    """Context manager para operaciones con retry manual.

    Útil cuando se necesita más control sobre la lógica de retry.

    Example:
        >>> async with RetryContext(max_attempts=3) as ctx:
        ...     while ctx.should_retry():
        ...         try:
        ...             result = await some_operation()
        ...             break
        ...         except SomeError as e:
        ...             await ctx.wait_and_retry(e)
    """

    def __init__(
        self,
        max_attempts: int = 3,
        delay: float = 1.0,
        backoff_multiplier: float = 2.0,
    ):
        self.max_attempts = max_attempts
        self.delay = delay
        self.backoff_multiplier = backoff_multiplier
        self.attempt = 0
        self.current_delay = delay
        self.last_error: Exception | None = None

    async def __aenter__(self) -> "RetryContext":
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> bool:
        return False

    def should_retry(self) -> bool:
        """Check if another retry attempt should be made."""
        return self.attempt < self.max_attempts

    async def wait_and_retry(self, error: Exception) -> None:
        """Wait before the next retry attempt."""
        self.attempt += 1
        self.last_error = error

        if self.attempt < self.max_attempts:
            logger.warning(
                f"Operation failed (attempt {self.attempt}/{self.max_attempts}): {error}. "
                f"Retrying in {self.current_delay:.1f}s..."
            )
            await asyncio.sleep(self.current_delay)
            self.current_delay *= self.backoff_multiplier
        else:
            logger.error(
                f"Operation failed after {self.max_attempts} attempts: {error}"
            )
            raise error
