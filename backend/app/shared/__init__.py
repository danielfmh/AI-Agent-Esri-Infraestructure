"""Constantes compartidas del sistema.

PRINCIPIO A2A:
    Solo exportamos LÍMITES TÉCNICOS, no decisiones de negocio.
    El LLM decide: zoom, buffer, colores, renderers, etc.
"""

from .constants import (
    SYSTEM_FIELDS,
    SYSTEM_FIELDS_LOWER,
    MAX_RECORD_COUNT,
    MAX_CATEGORICAL_FIELDS,
    MAX_DISTINCT_VALUES,
    MAX_NUMERIC_FIELDS_FOR_STATS,
    MAX_QUERY_RETRIES,
    HTTP_TIMEOUT_SECONDS,
    HTTP_RETRY_ATTEMPTS,
    DEFAULT_GEOCODER_URL,
    DEFAULT_CRS_WKID,
)

__all__ = [
    # System fields (ArcGIS technical)
    "SYSTEM_FIELDS",
    "SYSTEM_FIELDS_LOWER",
    # Technical limits (prevent LLM context overflow)
    "MAX_RECORD_COUNT",
    "MAX_CATEGORICAL_FIELDS",
    "MAX_DISTINCT_VALUES",
    "MAX_NUMERIC_FIELDS_FOR_STATS",
    "MAX_QUERY_RETRIES",
    # HTTP configuration
    "HTTP_TIMEOUT_SECONDS",
    "HTTP_RETRY_ATTEMPTS",
    # Geocoder
    "DEFAULT_GEOCODER_URL",
    "DEFAULT_CRS_WKID",
]
