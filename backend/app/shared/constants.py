"""Constantes de configuración del sistema.

Este módulo centraliza los valores de configuración técnica utilizados en el backend.

IMPORTANTE - PRINCIPIO A2A:
    Las constantes aquí son LÍMITES TÉCNICOS, no decisiones de negocio.
    El LLM decide: zoom, buffer, colores, renderers, etc.
    Estas constantes solo limitan: contexto, timeouts, reintentos.
"""

# ============================================================================
# CAMPOS DEL SISTEMA ARCGIS
# ============================================================================
# Campos que se deben ignorar en análisis de atributos y visualización
SYSTEM_FIELDS = frozenset([
    "OBJECTID",
    "FID",
    "GLOBALID",
    "OID",
    "SHAPE",
    "SHAPE_LENGTH",
    "SHAPE_AREA",
    "SHAPE__LENGTH",
    "SHAPE__AREA",
    "CREATED_DATE",
    "LAST_EDITED_DATE",
    "CREATED_USER",
    "LAST_EDITED_USER",
])

# Versión lowercase para comparaciones case-insensitive
SYSTEM_FIELDS_LOWER = frozenset(f.lower() for f in SYSTEM_FIELDS)


# ============================================================================
# CONSULTAS ARCGIS - LÍMITES TÉCNICOS
# ============================================================================
# Sistema de referencia espacial por defecto (WGS84)
DEFAULT_CRS_WKID = 4326

# Máximo de registros permitidos en una consulta (límite del servidor)
MAX_RECORD_COUNT = 2000

# Máximo de campos categóricos a analizar para valores únicos
# Las queries de distinct values son paralelas y livianas (1 por campo)
# Un valor alto asegura que el LLM tenga toda la info para decidir
MAX_CATEGORICAL_FIELDS = 15

# Máximo de valores únicos a recuperar por campo categórico
MAX_DISTINCT_VALUES = 15

# Máximo de campos numéricos para calcular estadísticas
MAX_NUMERIC_FIELDS_FOR_STATS = 5

# Máximo de campos a incluir en resúmenes para LLM
MAX_FIELDS_PER_FEATURE_SUMMARY = 8

# Máximo de reintentos para queries con autocorrección LLM
MAX_QUERY_RETRIES = 1

# Máximo de iteraciones de reflexión (ReAct pattern)
MAX_REFLECTION_ITERATIONS = 2


# ============================================================================
# CONFIGURACIÓN HTTP
# ============================================================================
# Timeout por defecto para requests HTTP (segundos)
HTTP_TIMEOUT_SECONDS = 60.0

# Número de reintentos para requests fallidos
HTTP_RETRY_ATTEMPTS = 3

# Delay base entre reintentos (segundos)
HTTP_RETRY_DELAY = 1.0


# ============================================================================
# SPOTLIGHT / VISUALIZACIÓN
# ============================================================================
# Máximo de atributos a mostrar en el panel spotlight de resultado único
MAX_SPOTLIGHT_ATTRS = 8


# ============================================================================
# GEOPROCESSING (GP) JOBS
# ============================================================================
# Intervalo de polling para estado de jobs GP (segundos)
GP_POLL_INTERVAL_SECONDS = 5

# Timeout máximo para un job GP (segundos) - 10 minutos
GP_JOB_TIMEOUT_SECONDS = 600

# Prefijo para servicios temporales creados por análisis espacial
GP_TEMP_SERVICE_PREFIX = "_temp_spatial_"

# Máximo de features de entrada para una herramienta GP
GP_MAX_INPUT_FEATURES = 100000


# ============================================================================
# GEOCODIFICACIÓN
# ============================================================================
# URL del geocodificador por defecto (Esri World Geocoder)
DEFAULT_GEOCODER_URL = (
    "https://geocode.arcgis.com/arcgis/rest/services/World/GeocodeServer/findAddressCandidates"
)
