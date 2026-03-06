# Memoria Compartida (SharedMemory)

## Proposito

La memoria compartida permite que los agentes:
1. **Compartan contexto** entre llamadas
2. **Eviten trabajo duplicado** (cache de metadata con TTL 300s)
3. **Mantengan historial** de decisiones y conversacion
4. **Persistan estado** durante una sesion
5. **Soporten multi-turn** (refinamiento, re-visualizacion)

---

## Estructura de Datos

### SharedMemory

```python
@dataclass
class SharedMemory:
    session_id: str

    # === HISTORIAL DE DECISIONES ===
    decision_history: list[AgentDecision] = field(default_factory=list)
    reasoning_chain: list[str] = field(default_factory=list)

    # === CACHE DE METADATA (TTL 300 segundos) ===
    service_metadata_cache: dict[str, dict] = field(default_factory=dict)
    cache_timestamps: dict[str, datetime] = field(default_factory=dict)
    field_statistics_cache: dict[str, dict[str, FieldStats]] = field(default_factory=dict)

    # === ESTADO DE CAPAS ===
    active_layers: dict[str, LayerState] = field(default_factory=dict)
    current_extent: Extent | None = None
    selected_layer_id: str | None = None

    # === CONVERSACION ===
    messages: list[ConversationMessage] = field(default_factory=list)

    # === RESULTADOS ===
    last_query_result: QueryResult | None = None
    pending_actions: list[dict] = field(default_factory=list)

    # === PREFERENCIAS/CONTEXTO ===
    user_preferences: dict[str, Any] = field(default_factory=dict)
    # Contiene: arcgis_token, available_services, map_context, conversation_history
```

### AgentDecision

```python
@dataclass
class AgentDecision:
    agent: str              # "planner", "executor", "visualizer"
    decision_type: str      # "execution_plan", "query", "visualization"
    input_context: str      # Que recibio el agente
    output: dict[str, Any]  # Que decidio
    reasoning: str          # Por que lo decidio
    timestamp: datetime     # Cuando (auto-generado)
```

### LayerState

```python
@dataclass
class LayerState:
    layer_id: str
    layer_type: str                    # "hospitales", "ambulancias"
    service_url: str
    definition_expression: str = "1=1"
    renderer_type: str | None = None
    visible: bool = True
    feature_count: int = 0
```

### QueryResult

```python
@dataclass
class QueryResult:
    layer_type: str
    feature_count: int
    definition_expression: str
    service_url: str
    field_statistics: dict[str, Any] | None = None
    data_summary: DataSummaryForLLM | None = None
    visualization_hint: str | None = None      # Del Planner
    visualization_field: str | None = None     # Del Executor
    renderer_type: str | None = None           # Del Visualizer (post-render)
    timestamp: datetime = field(default_factory=datetime.now)
```

### DataSummaryForLLM

```python
@dataclass
class DataSummaryForLLM:
    total_features: int
    returned_features: int
    field_statistics: dict[str, FieldStats]     # MIN, MAX, AVG por campo
    categorical_values: dict[str, list[str]]    # Max 15 valores unicos
    extent: Extent | None
    geometry_type: str
    fields: list[FieldInfo]
    sample_features: list[dict] = []            # Max 3 muestras
```

### Otras Estructuras

```python
@dataclass
class FieldStats:
    min: float
    max: float
    avg: float
    std: float | None = None
    count: int = 0

@dataclass
class Extent:
    xmin: float
    ymin: float
    xmax: float
    ymax: float
    spatial_reference: int = 4326

    @property
    def center(self) -> tuple[float, float]
    @property
    def span(self) -> tuple[float, float]

@dataclass
class FieldInfo:
    name: str
    type: str       # esriFieldTypeString, esriFieldTypeDouble, etc.
    alias: str | None = None

@dataclass
class ConversationMessage:
    role: str       # "user" or "assistant"
    content: str
    intent: str | None = None
    timestamp: datetime = field(default_factory=datetime.now)
```

---

## Ciclo de Vida de la Memoria

### Creacion

```python
# En MemoryStore (singleton global)
memory = get_memory_store().get_or_create(session_id)
```

### Uso por Agentes

```python
# 1. Orchestrator obtiene memoria
memory = get_memory_store().get_or_create(session_id)

# 2. Agrega mensaje del usuario
memory.add_message("user", user_message)

# 3. Inyecta contexto de sesion
self._inject_session_context(memory, session_context)

# 4. Planner registra decision
self.record_decision(memory, "execution_plan", user_message, plan, reasoning)

# 5. Executor cachea metadata
memory.cache_service_metadata(service_url, metadata)

# 6. Executor guarda resultado
memory.last_query_result = QueryResult(
    layer_type="hospitales",
    feature_count=117,
    definition_expression="1=1",
    service_url="https://...",
    field_statistics={...},
)

# 7. Orchestrator actualiza renderer_type
memory.last_query_result.renderer_type = renderer.get("type")

# 8. Agrega respuesta del asistente
memory.add_message("assistant", narration_text, intent)
```

### Limpieza

```python
# MemoryStore.cleanup_old_sessions() es placeholder en V1
# SessionManager.cleanup_expired_sessions() funciona con max_idle_minutes
```

---

## Caching de Metadata

### Problema que Resuelve

Cada query a ArcGIS necesita metadata del servicio (campos, tipos, etc.). Sin cache:
```
Usuario: "Muestrame hospitales"  -> GET /metadata
Usuario: "Filtra por tipo"       -> GET /metadata (REPETIDO!)
```

### Implementacion (TTL 300 segundos)

```python
def cache_service_metadata(self, service_url: str, metadata: dict) -> None:
    self.service_metadata_cache[service_url] = metadata
    self.cache_timestamps[service_url] = datetime.now()

def get_cached_metadata(self, service_url: str, max_age_seconds: int = 300) -> dict | None:
    cached = self.service_metadata_cache.get(service_url)
    if not cached:
        return None
    ts = self.cache_timestamps.get(service_url)
    if ts and (datetime.now() - ts).total_seconds() > max_age_seconds:
        return None  # Expirado
    return cached
```

### Uso en Executor

```python
async def _get_metadata_cached(self, client, service_url, memory):
    cached = memory.get_cached_metadata(service_url)
    if cached:
        return cached  # Evita llamada HTTP

    metadata = await client.get_service_metadata(service_url)
    memory.cache_service_metadata(service_url, metadata)
    return metadata
```

### Re-Visualize Path (Orchestrator)

Cuando intent es "visualize" y hay datos previos, el cache provee:
```python
cached_meta = memory.get_cached_metadata(qr.service_url)
if cached_meta:
    rebuilt["metadata"]["geometry_type"] = cached_meta.get("geometryType", "")
    rebuilt["display_field"] = cached_meta.get("displayField", "")
    rebuilt["field_aliases"] = {
        f.get("name"): f.get("alias", f.get("name"))
        for f in cached_meta.get("fields", [])
    }
```

---

## Historial de Decisiones

### Registro de Decision (BaseA2AAgent)

```python
def record_decision(self, memory, decision_type, input_context, output, reasoning):
    decision = AgentDecision(
        agent=self.name,
        decision_type=decision_type,
        input_context=input_context,
        output=output,
        reasoning=reasoning,
    )
    memory.add_decision(decision)
    # Tambien agrega a reasoning_chain: "[agent] reasoning"
```

### Consulta de Historial

```python
# Obtener decisiones recientes de un agente
recent = memory.get_recent_decisions(agent="visualizer", limit=3)

# Todas las decisiones de query
queries = [d for d in memory.decision_history if d.decision_type == "query"]
```

---

## Multi-Turn Context

### get_last_visualization_context()

```python
def get_last_visualization_context(self) -> str:
    if not self.last_query_result:
        return ""
    qr = self.last_query_result
    parts = [
        f"Ultima consulta: capa '{qr.layer_type}', {qr.feature_count} features",
        f"Filtro: {qr.definition_expression}",
    ]
    if qr.visualization_field:
        parts.append(f"Visualizado por campo: {qr.visualization_field}")
    if qr.renderer_type:
        parts.append(f"Renderer: {qr.renderer_type}")
    if qr.visualization_hint:
        parts.append(f"Hint de visualizacion: {qr.visualization_hint}")
    return "\n".join(parts)
```

### Uso en Planner

El Planner usa este contexto para detectar:
- **Refinamiento**: "filtra esos por X" -> agrega WHERE al query existente
- **Re-visualizacion**: "ahora por colores" -> reusa datos, cambia renderer
- **Navegacion**: "acercate" -> camera_move sin re-query
- **Analisis**: "distribucion por campo" -> GROUP BY sobre datos existentes

---

## Manejo de Capas Activas

### Actualizar/Crear Capa

```python
def update_layer(self, layer_id: str, **updates: Any) -> None:
    if layer_id in self.active_layers:
        layer = self.active_layers[layer_id]
        for key, value in updates.items():
            if hasattr(layer, key):
                setattr(layer, key, value)
    else:
        self.active_layers[layer_id] = LayerState(
            layer_id=layer_id,
            layer_type=updates.get("layer_type", "unknown"),
            service_url=updates.get("service_url", ""),
            definition_expression=updates.get("definition_expression", "1=1"),
            renderer_type=updates.get("renderer_type"),
            visible=updates.get("visible", True),
        )
```

### Obtener Capa Seleccionada

```python
def get_selected_layer(self) -> LayerState | None:
    if self.selected_layer_id and self.selected_layer_id in self.active_layers:
        return self.active_layers[self.selected_layer_id]
    return None
```

---

## Dos Sistemas de Memoria

El sistema tiene DOS sistemas de estado de sesion que coexisten:

### SessionState (SessionManager)
- **Archivo**: `models/session.py` + `services/session_manager.py`
- Conversation history (max 12 mensajes)
- Active layers (ActiveLayerState con layer_title, is_selected)
- Map view state (center, zoom, tilt, heading)
- Last query result (QueryResultSummary)
- DynamicServiceRegistry por sesion

### SharedMemory (A2A MemoryStore)
- **Archivo**: `a2a/memory.py`
- Decision history + reasoning chain
- Service metadata cache (TTL 300s)
- Active layers (LayerState simplificado)
- Conversation messages
- Last query result (QueryResult con mas campos)
- User preferences (token, available_services, etc.)

### Sincronizacion

`_inject_session_context()` es una funcion standalone en `graph.py` que se invoca en el nodo `init`
del StateGraph de LangGraph. Copia de SessionState -> SharedMemory:
- selected_layer, available_services, map_context, conversation_history, last_query_result

Anteriormente esta logica vivia en el Orchestrator directamente, pero con la migracion a LangGraph
se movio al nodo `init` del grafo para ejecutarse al inicio de cada pipeline.

---

## MemoryStore (Singleton Global)

```python
class MemoryStore:
    def get_or_create(self, session_id: str) -> SharedMemory
    def get(self, session_id: str) -> SharedMemory | None
    def delete(self, session_id: str) -> None
    def cleanup_old_sessions(self, max_age_minutes: int = 60) -> int  # PLACEHOLDER - siempre retorna 0

# Uso global
memory = get_memory_store().get_or_create(session_id)
```

**ATENCION:** `cleanup_old_sessions()` es un **PLACEHOLDER** que siempre retorna 0.
No hay tracking de edad de sesiones ni eliminacion automatica. Esto significa que las sesiones
en `_memories` crecen indefinidamente y nunca se liberan, lo cual constituye un **memory leak
en produccion**. SessionManager tiene su propio `cleanup_expired_sessions()` que si funciona
con `max_idle_minutes`, pero MemoryStore (A2A) no tiene equivalente funcional.

---

## Ejemplo Completo: Flujo de Memoria

### Solicitud 1: "Muestrame hospitales"

```python
# 1. Orchestrator crea/obtiene memoria
memory = get_memory_store().get_or_create("session-123")

# 2. Agrega mensaje del usuario
memory.add_message("user", "Muestrame hospitales")

# 3. Planner registra su decision
memory.add_decision(AgentDecision(
    agent="planner",
    decision_type="execution_plan",
    input_context="Muestrame hospitales",
    output={"intent": "both", "agents": ["consultor", "visualizador"]},
    reasoning="Usuario quiere ver hospitales"
))

# 4. Executor cachea metadata (TTL 300s)
memory.cache_service_metadata("https://.../Hospitales", {"fields": [...], ...})

# 5. Executor guarda resultado
memory.last_query_result = QueryResult(
    layer_type="hospitales",
    feature_count=117,
    definition_expression="1=1",
    service_url="https://.../Hospitales",
    field_statistics={"poblacion": {"min": 100, "max": 50000, ...}},
)

# 6. Orchestrator actualiza renderer_type post-visualizacion
memory.last_query_result.renderer_type = "unique-value"

# 7. Agrega respuesta del asistente
memory.add_message("assistant", "Encontre 117 hospitales.", "both")
```

### Solicitud 2: "Ahora por colores de severidad" (Re-visualize)

```python
# 1. Planner detecta intent="visualize" via get_last_visualization_context()
# 2. Orchestrator reconstruye geo_data desde memory.last_query_result + metadata cache
# 3. Visualizer genera nueva simbologia sin re-consultar datos
# 4. Orchestrator actualiza renderer_type
```

### Solicitud 3: "Filtra solo los publicos" (Refinamiento)

```python
# 1. Planner detecta refinamiento, genera filter_hint
# 2. Executor lee current_filter de memory.get_selected_layer()
# 3. LLM combina filtros: "(filtro_anterior) AND tipo_de_pr = 'Publica'"
# 4. Executor actualiza memory con nuevo QueryResult
```

---

## Diagnostico (Febrero 2026)

### Estado: ACEPTABLE - Memory leak pendiente

| Componente | Estado | Nota |
|------------|--------|------|
| SharedMemory dataclass | BUENO | Campos completos, bien tipado |
| QueryResult | BUENO | Pipeline hint->field->renderer funcional |
| MetadataCache (TTL 300s) | BUENO | Sin eviction policy (crece indefinidamente) |
| MemoryStore singleton | ACEPTABLE | `cleanup_old_sessions()` es PLACEHOLDER |
| Dos sistemas de memoria | FUNCIONAL | Sincronizacion via _inject_session_context() |

### Problemas Criticos
1. **Memory leak**: `cleanup_old_sessions()` retorna 0 siempre -- sesiones nunca se limpian
2. **MemoryStore in-process only**: No escala con multiples workers/replicas
3. **decision_history sin limite**: Puede crecer indefinidamente por sesion
4. **metadata_cache sin eviction**: Solo TTL check en lectura, nunca elimina entradas viejas
