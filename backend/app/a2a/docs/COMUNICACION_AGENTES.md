# Comunicacion entre Agentes

## Modelo de Comunicacion

El sistema A2A usa un modelo de **orquestacion centralizada**:

```
                    +------------------+
                    |   ORCHESTRATOR   |
                    |   (Coordinador)  |
                    +--------+---------+
                             |
           +-----------------+-----------------+
           |                 |                 |
           v                 v                 v
    +----------+      +----------+      +----------+
    | PLANNER  |      | EXECUTOR |      |VISUALIZER|
    +----------+      +----------+      +----------+
```

**Los agentes NO se comunican directamente entre si.**
Todo pasa por el Orchestrator que coordina la secuencia.

---

## Flujo de Comunicacion (LangGraph)

El flujo ya no es coordinado por llamadas directas del Orchestrator a los agentes.
En su lugar, un **LangGraph StateGraph** define nodos y routing condicional. El Orchestrator
es un wrapper ligero que construye el grafo (lazy) e invoca `astream()`.

### Secuencia Tipica (Nodos del StateGraph)

```
1. WebSocket -> Orchestrator.process_user_message_stream()
   Orchestrator invoca graph.astream(stream_mode=["custom", "values"])

2. Nodo init
   - Obtiene/crea SharedMemory
   - Agrega mensaje del usuario
   - Ejecuta _inject_session_context() para sincronizar SessionState -> SharedMemory
   - Inyecta arcgis_token en user_preferences

3. Nodo planner
   - Llama a planner.run() -> internamente planner.plan()
   - Emite streaming via get_stream_writer()
   - output: {intent, agents, parameters, confidence, needs_clarification}

4. Routing condicional (post-planner)
   - Si needs_clarification -> finalize
   - Si intent en (greeting, help) -> finalize
   - Si intent == "visualize" -> nodo visualizer (sin pasar por executor)
   - Si intent requiere datos -> nodo executor

5. Nodo executor (si aplica)
   - Llama a executor.run() -> internamente executor.execute()
   - Emite streaming via get_stream_writer()
   - En error: invoca _replan_and_retry()
   - En 0 resultados: invoca _retry_zero_results()
   - output: {geo_data, narration} o {error, narration}

6. Nodo visualizer (si aplica)
   - Llama a visualizer.run() -> internamente visualizer.visualize()
   - Emite streaming via get_stream_writer()
   - output: {visualization_config, actions, narration}

7. Nodo finalize
   - Consolida narration_text, actions, visualization_config
   - Actualiza renderer_type en memory.last_query_result
   - Agrega mensaje del asistente a memoria

8. WebSocket consume eventos del stream:
   - "custom" events -> progress updates en tiempo real
   - "values" events -> estado final del pipeline
```

### Diagrama de Secuencia (LangGraph)

```
Usuario    WebSocket    Orchestrator    LangGraph     Planner    Executor    Visualizer
   |           |             |          StateGraph       |           |            |
   |--mensaje->|             |             |             |           |            |
   |           |--astream--->|             |             |           |            |
   |           |             |--invoke---->|             |           |            |
   |           |             |             |--init------>|           |            |
   |           |<==custom event (processing)==|          |           |            |
   |           |             |             |--run()----->|           |            |
   |           |             |             |<---plan-----|           |            |
   |           |<==custom event (processing)==|          |           |            |
   |           |             |             |--routing--->|           |            |
   |           |             |             |--run()---------------->|            |
   |           |             |             |<--geo_data-------------|            |
   |           |<==custom event (processing)==|          |           |            |
   |           |             |             |--run()------------------------------>|
   |           |             |             |<--actions+config-----------------------|
   |           |             |             |--finalize-->|           |            |
   |           |<==values event (final state)==|         |           |            |
   |           |             |             |             |           |            |
   |           |<-narration--|             |             |           |            |
   |           |<-action(s)--|             |             |           |            |
   |           |<-visualization            |             |           |            |
   |           |<-data-------|             |             |           |            |
   |           |<-complete---|             |             |           |            |
   |<--events--|             |             |             |           |            |
```

### Flujo con Clarificacion

```
Usuario    WebSocket    Orchestrator    Planner
   |           |             |             |
   |--mensaje->|             |             |
   |           |--process--->|             |
   |           |             |--plan()---->|
   |           |             |<-needs_clar-|
   |           |<-clarifictn-|             |
   |<--opcions-|             |             |
   |           |             |             |
   |--respuest>|             |             |
   |           |--clar_resp->|             |  (enriched_message)
   |           |--process--->|             |
   |           |             |--plan()---->|
   |           |             |<---plan-----|
   |           |   ... flujo normal ...    |
```

---

## Paso de Datos entre Agentes

### Firmas de Metodo Reales

Cada agente tiene un metodo `run()` que sirve como adapter para los nodos de LangGraph.
El nodo del grafo llama a `run()`, y este internamente invoca el metodo especializado
(`plan()`, `execute()`, o `visualize()`).

#### Planner.run() / Planner.plan()
```python
# run() es el adapter invocado por el nodo LangGraph
async def run(self, context: AgentContext) -> AgentResult:
    result = await self.plan(context.user_message, context.memory, context.session_context)
    return AgentResult(output=result, ...)

# plan() contiene la logica real
async def plan(
    self,
    user_message: str,
    memory: SharedMemory,
    session_context: dict[str, Any] | None = None,
) -> dict[str, Any]
```

#### Executor.run() / Executor.execute()
```python
# run() es el adapter invocado por el nodo LangGraph
async def run(self, context: AgentContext) -> AgentResult:
    result = await self.execute(context.user_message, context.parameters, context.memory, ...)
    return AgentResult(output=result, ...)

# execute() contiene la logica real
async def execute(
    self,
    user_message: str,
    plan_parameters: dict[str, Any],
    memory: SharedMemory,
    arcgis_token: str = "",
    session_context: dict[str, Any] | None = None,
) -> dict[str, Any]
```

#### Visualizer.run() / Visualizer.visualize()
```python
# run() es el adapter invocado por el nodo LangGraph
async def run(self, context: AgentContext) -> AgentResult:
    result = await self.visualize(context.user_message, context.parameters, context.memory, context.geo_data, ...)
    return AgentResult(output=result, ...)

# visualize() contiene la logica real
async def visualize(
    self,
    user_message: str,
    plan_parameters: dict[str, Any],
    memory: SharedMemory,
    geo_data: dict[str, Any] | None,
    session_context: dict[str, Any] | None = None,
) -> dict[str, Any]
```

### Que recibe cada agente

#### Planner recibe:
```python
# user_message: string del usuario
# memory: SharedMemory de la sesion
# session_context: dict desde SessionFacade (pasado al _build_context)
{
    "conversation_history": "...",          # Historial formateado
    "available_services": "hosp, amb...",   # Servicios disponibles (string)
    "service_keys": ["hospitales", ...],    # Claves de servicios (list)
    "service_names": ["Hospitales", ...],   # Nombres de servicios (list)
    "map_context": "WebMap: Emergencias",   # Contexto del mapa
    "selected_layer_info": "Capa: ...",     # Info de capa seleccionada (string)
    "selected_layer": {...},                # Capa seleccionada (dict)
    "last_query_result": {...},             # Ultimo resultado (dict)
}
# Planner._build_context() tambien agrega "last_query_context" desde memory
```

#### Planner retorna:
```python
# Caso: plan de ejecucion
{
    "intent": "both",                     # query, visualize, both, analyze, navigate, greeting, help
    "agents": ["consultor", "visualizador"],
    "parameters": {
        "layer_type": "hospitales",
        "filter_hint": "tipo publico",
        "visualization_hint": "por tipo de hospital",
        "visualization_field_hint": "tipo_de_pr",
        "analyze_hint": "distribucion por tipo",
        "group_by_field": "tipo_de_pr",
    },
    "confidence": 0.85,
    "confidence_factors": ["Capa clara", "Intent explicito"],
    "suggested_next_steps": ["Filtrar por tipo", "Ver estadisticas"],
    "response": "",                       # Vacio si no es greeting/help
}

# Caso: clarificacion
{
    "needs_clarification": True,
    "clarification": {
        "message": "Que datos quieres ver?",
        "questions": [
            {
                "question": "Que tipo de capa?",
                "options": ["Hospitales", "Ambulancias", "Incidentes"]
            }
        ]
    }
}
```

#### Executor recibe (plan_parameters):
```python
{
    "layer_type": "hospitales",
    "filter_hint": "tipo publico",          # None si sin filtro
    "visualization_hint": "por tipo",
    "visualization_field_hint": "tipo_de_pr",
    "analyze_hint": "distribucion por tipo", # Solo para intent analyze
    "group_by_field": "tipo_de_pr",          # Solo para intent analyze
}
```

#### Executor retorna:
```python
# Caso exitoso
{
    "geo_data": {
        # --- Datos principales ---
        "features": [...],                  # Max 5 muestras (NO todos)
        "count": 117,                       # filtered_count real
        "filtered_count": 117,              # Conteo real de features
        "service": "Hospitales",            # Nombre del servicio
        "service_url": "https://...",
        "definition_expression": "1=1",     # WHERE para frontend
        "layer_type": "hospitales",
        "extent": {...},                    # Extent de features

        # --- Display ---
        "display_field": "nombre",          # Campo para labels/callouts
        "field_aliases": {"nombre": "Nombre del Hospital", ...},

        # --- Estadisticas ---
        "field_statistics": {"poblacion": {"min": 100, "max": 50000, ...}},
        "categorical_field_values": {"tipo_de_pr": ["Publica", "Privada"]},

        # --- Contexto de filtro (para Visualizer) ---
        "applied_filter": "tipo_de_pr = 'Publica'",  # None si 1=1
        "filter_field": "tipo_de_pr",                 # Campo del WHERE

        # --- Hints de visualizacion ---
        "visualization_field": "tipo_de_pr",   # Campo real mapeado
        "visualization_hint": "por tipo",       # Hint del Planner

        # --- GROUP BY (solo intent analyze) ---
        "group_by_stats": [{"value": "Publica", "count": 80}, ...],

        # --- Metadata del servicio ---
        "metadata": {
            "geometry_type": "esriGeometryPoint",
            "object_id_field": "OBJECTID",
            "display_field": "nombre",
            "numeric_fields": ["poblacion", "camas"],
            "date_fields": ["fecha_creacion"],
            "string_fields": ["nombre", "tipo_de_pr"],
        },

        # --- Paginacion ---
        "pagination": {
            "offset": 0,
            "limit": 50,           # result_record_count
            "returned": 50,        # len(features) del batch
            "total": 117,          # filtered_count
            "hasMore": True,
        },
    },
    "narration": "Encontre 117 hospitales, incluyendo: Hospital Central, ..."
}

# Caso error
{
    "error": "Campo 'tipo' no existe",
    "narration": "Error en la consulta: Campo 'tipo' no existe"
}

# Caso sin servicio (skip_visualization=True)
{
    "geo_data": {"features": [], "count": 0, "layer_type": "hospitales"},
    "narration": "No encontre 'hospitales'. Servicios disponibles: ...",
    "skip_visualization": True,
}
```

#### Visualizer recibe geo_data:

El Visualizer recibe exactamente el `geo_data` del Executor (o el `rebuilt` del Orchestrator en re-visualize).

#### Visualizer retorna:
```python
{
    "visualization_config": {
        "feature_layer": {
            "service_url": "https://...",          # NO "url"
            "definition_expression": "1=1",
            "layer_type": "hospitales",
            "display_field": "nombre",
            "geometry_type": "esriGeometryPoint",
            "renderer": {
                "type": "unique-value",
                "field": "tipo_de_pr",
                "unique_values": [
                    {"value": "Publica", "symbol": {"color": [0, 200, 255, 0.85]}},
                    {"value": "Privada", "symbol": {"color": [255, 100, 0, 0.85]}},
                ],
                "default_symbol": {"color": [128, 128, 128, 0.7]},
            },
            "cluster": {"enabled": False},
            "popup_template": {"title_field": "nombre", "priority_fields": [], "field_aliases": {}},
            "filtered_count": 117,
            "elevation_info": {"mode": "relative-to-ground"},
            "opacity": 1.0,
            "zoom_to_extent": True,
            "label_field": "nombre",
            "labels_visible": True,
        },
        "use_feature_layer": True,
        "camera_action": {"type": "goto", "target": {...}, "duration": 2000},
        "symbology": {"layer_type": "hospitales", "renderer": {...}, "reasoning": "...", "insight": "..."},
        "clear_previous": True,
        "filtered_count": 117,
        "returned_count": 117,
        "is_spotlight": False,
        "spotlight_data": None,
        "markers": [],
        "highlight_ids": [1, 2, 3, 4, 5],
    },
    "actions": [
        # Orden real de _build_actions():
        {"type": "camera_move", "payload": {...}},       # Solo si no spotlight y no zoom_to_extent
        {"type": "clear_feature_layers", "payload": {}},
        {"type": "add_feature_layer", "payload": {...}},
        # Spotlight path (si 1 feature):
        # {"type": "camera_move", "payload": {...}},
        # {"type": "show_spotlight", "payload": {...}},
    ],
    "narration": "Encontre 117 elementos. [insight del LLM]"
}
```

---

## Memoria Compartida como Canal

Aunque los agentes no se comunican directamente, comparten informacion via **SharedMemory**:

### Escriben a Memoria:
```python
# Planner registra su plan
self.record_decision(memory, "execution_plan", user_message, plan, reasoning)

# Executor cachea metadata (TTL 300s)
memory.cache_service_metadata(service_url, metadata)

# Executor guarda resultado de query
memory.last_query_result = QueryResult(
    layer_type="hospitales",
    feature_count=117,
    definition_expression="1=1",
    service_url="https://...",
    field_statistics={...},
    visualization_hint="por tipo",
    visualization_field="tipo_de_pr",
)

# Orchestrator actualiza renderer_type post-visualizacion
memory.last_query_result.renderer_type = "unique-value"

# Orchestrator agrega mensajes
memory.add_message("user", user_message)
memory.add_message("assistant", narration_text, intent)
```

### Leen de Memoria:
```python
# Executor lee filtro actual (para refinamiento)
current_layer = memory.get_selected_layer()
if current_layer:
    current_filter = current_layer.definition_expression

# Planner lee contexto de ultima visualizacion (multi-turn)
viz_context = memory.get_last_visualization_context()
# Retorna: "Ultima consulta: capa 'hospitales', 117 features\nFiltro: 1=1\n..."

# Executor/Visualizer leen preferencias inyectadas
conversation_history = memory.user_preferences.get("conversation_history", "")
map_context = memory.user_preferences.get("map_context", "")
available_services = memory.user_preferences.get("available_services", "")

# Executor lee metadata cacheada
cached_meta = memory.get_cached_metadata(service_url)  # None si expirado (>300s)
```

---

## Protocolo A2A (LEGACY - NO USADO)

**NOTA:** Esta seccion documenta infraestructura legacy que existe en `protocol.py` pero
que **NO se usa en el flujo principal**. El archivo `bus.py` fue eliminado. La clase
`MessageBus` definida en `protocol.py` todavia existe en el codigo pero es completamente
inactiva. El flujo real usa LangGraph StateGraph con nodos y routing condicional (ver
seccion "Flujo de Comunicacion" arriba).

### Tipos de Mensaje (LEGACY)

```python
class MessageType(Enum):
    REQUEST = "request"            # Pedir accion
    RESPONSE = "response"          # Responder a request
    DELEGATE = "delegate"          # Delegar a otro agente
    NOTIFY = "notify"              # Notificacion broadcast
    CLARIFICATION = "clarification" # Pedir clarificacion al usuario
```

### Estructura de Mensaje (LEGACY)

```python
@dataclass
class A2AMessage:
    type: MessageType                      # Tipo de mensaje
    from_agent: str                        # Origen
    intent: str                            # Intencion (ej: "execute_query")
    payload: dict[str, Any]                # Datos
    to_agent: str | None = None            # Destino (None = broadcast)
    id: str = uuid4()                      # UUID unico (auto-generado)
    parent_message_id: str | None = None   # Para encadenar respuestas
    timestamp: datetime = datetime.now()   # Auto-generado
```

### MessageBus (LEGACY - NO USADO)

La clase `MessageBus` existe en `protocol.py` pero **nunca se instancia ni se invoca**.
El archivo `bus.py` que contenia la implementacion con asyncio.Queue fue eliminado.
El flujo real de comunicacion entre agentes se realiza a traves del LangGraph StateGraph,
donde cada nodo invoca `agent.run()` y los datos fluyen via `PipelineState` (TypedDict).

---

## Manejo de Errores en Comunicacion

### LLM no responde o retorna JSON invalido

Cada agente tiene fallbacks:
```python
# Planner: defaults seguros
if "intent" not in plan:
    plan["intent"] = "query"

# Executor: query basica
except Exception as e:
    return {"where_clause": "1=1", "result_record_count": 50}

# Visualizer: simbologia default
except Exception as e:
    return copy.deepcopy(DEFAULT_SYMBOLOGY)
```

### Executor falla -> Re-planificacion

```python
# graph.py: _replan_and_retry() invocado desde nodo executor
if query_result.get("error"):
    retry_result = await _replan_and_retry(state, planner, executor, query_result["error"])
    if retry_result:
        query_result = retry_result
```

### 0 resultados con filtro -> Retry sin filtro

```python
# graph.py: _retry_zero_results() invocado desde nodo executor
if geo_data.get("count", 0) == 0 and applied_filter != "1=1":
    broader_geo_data = await _retry_zero_results(state, executor, geo_data, parameters)
    if broader_geo_data:
        geo_data = broader_geo_data
```

### Azure Content Filter

```python
# base_agent.py detecta y reintenta con contexto reducido
if self._is_content_filter_error(e):
    response = await self._retry_with_reduced_context(system_prompt, user_prompt)

# Orchestrator muestra mensaje limpio si aun falla
if "content_filter" in error_str:
    result["narration_text"] = "El proveedor de IA filtro esta solicitud..."
```

---

## Acciones: del Agente al Frontend

### Pipeline de Acciones

```
Visualizer._build_actions() -> result["actions"] -> Orchestrator -> WebSocket -> Frontend
```

El Visualizer genera una lista de acciones via `_build_actions()`:
```python
actions = []
# 1. camera_move (SOLO si NO spotlight y NO zoom_to_extent)
if camera_action and not will_zoom and not is_spotlight:
    actions.append({"type": "camera_move", "payload": camera_action})
# 2. clear_feature_layers (si clear_previous=True)
actions.append({"type": "clear_feature_layers"})
# 3. add_feature_layer (renderer ya embebido en payload)
actions.append({"type": "add_feature_layer", "payload": feature_layer})
# 4. set_symbology (SOLO si re-visualize, NO con add_feature_layer)
if symbology and not adding_layer:
    actions.append({"type": "set_symbology", "payload": symbology_payload})
# 5. Spotlight path (si 1 feature):
if is_spotlight:
    actions.append({"type": "camera_move", "payload": camera_action})
    actions.append({"type": "show_spotlight", "payload": spotlight_data})
```

### Tipos de Acciones

| Accion | Payload | Cuando |
|--------|---------|--------|
| `clear_feature_layers` | `{}` | Siempre antes de agregar capa |
| `add_feature_layer` | URL, renderer, WHERE, elevation | Query nueva |
| `camera_move` / `goto` | center, zoom, tilt, heading | Siempre con visualizacion |
| `set_symbology` | renderer, layer_id | Solo re-visualizacion (sin nueva capa) |
| `show_spotlight` | feature data, camera | 1 solo resultado |
| `highlight` | OIDs, layer_id | Resaltar features especificos |

### Race Condition: set_symbology + add_feature_layer

**NO** se envia `set_symbology` junto con `add_feature_layer`:
- El renderer ya va embebido en el payload de `add_feature_layer`
- Si se envian ambos, el layer puede no estar cargado cuando llega `set_symbology`
- Resultado: `geometryType` undefined, todo se renderiza como punto

---

## WebSocket: Events del Backend al Frontend

### Streaming Dual Mode (LangGraph)

websocket.py consume el stream del Orchestrator usando `astream(stream_mode=["custom", "values"])`:
- **"custom" events**: Progress updates emitidos por `get_stream_writer()` en cada nodo.
  Se reenvian al frontend en tiempo real como eventos "processing" con step/node info.
- **"values" events**: Snapshots del estado completo del pipeline (`PipelineState`).
  El snapshot final contiene narration_text, actions, visualization_config, geo_data.

### Secuencia de Events

```python
# websocket.py consume astream() y envia en orden:
# --- Durante ejecucion (custom events) ---
1. "processing"     -> {step, node}              # Streaming de progreso via get_stream_writer()

# --- Al finalizar (values event final) ---
2. "clarification"  -> {message, questions}       # O clarificacion (y return)
3. "narration"      -> {text}                     # Texto para TTS/display
4. action(s)        -> {type, payload}            # Cada accion individualmente
5. "visualization"  -> {feature_layer, camera}    # Config completa
6. "data"           -> {count, service, layer_type, pagination}  # Resumen de datos
7. "complete"       -> {success}                  # Fin de procesamiento
```

### Events de Sincronizacion (Frontend -> Backend)

| Event | Payload | Manejo |
|-------|---------|--------|
| `sync_map_view` | center, zoom, tilt, heading | `facade.update_map_view()` |
| `sync_layer_added` | layer_id, title, url, WHERE | `facade.update_layer()` + `set_selected_layer()` |
| `sync_layer_selected` | layer_id | `facade.set_selected_layer()` |
| `sync_layer_removed` | layer_id | `facade.remove_layer()` |
| `sync_layer_updated` | layer_id, WHERE, visible, renderer_type | `facade.update_layer()` |
| `sync_layers_cleared` | - | `facade.clear_layers()` |

### Clarification Response

```python
# Frontend envia:
{"type": "clarification_response", "payload": {"answer": "Hospitales", "original_question": "..."}}

# websocket.py combina y re-procesa:
enriched_message = f"{original_question} - respuesta del usuario: {answer}"
result = await process_message(orchestrator, websocket, enriched_message, ...)
```

---

## Inyeccion de Contexto de Sesion

### _inject_session_context() (graph.py, nodo init)

Funcion standalone en `graph.py` invocada en el nodo `init` del StateGraph.
Sincroniza de SessionState (SessionManager) a SharedMemory (A2A):

```python
# graph.py - funcion standalone (no metodo de Orchestrator)
def _inject_session_context(memory: SharedMemory, context: dict[str, Any]) -> None:
    # 1. Capa seleccionada -> memory.selected_layer_id + active_layers
    if context.get("selected_layer"):
        memory.selected_layer_id = layer["layer_id"]
        memory.update_layer(layer["layer_id"], ...)

    # 2. Servicios disponibles -> user_preferences
    memory.user_preferences["available_services"] = context["available_services"]

    # 3. Contexto del mapa -> user_preferences
    memory.user_preferences["map_context"] = context["map_context"]

    # 4. Historial de conversacion -> user_preferences
    memory.user_preferences["conversation_history"] = context["conversation_history"]

    # 5. Ultimo resultado -> memory.last_query_result (si no existe)
    if context.get("last_query_result") and not memory.last_query_result:
        memory.last_query_result = QueryResult(...)
```

### Flujo Re-Visualize (sin re-consultar)

Cuando intent es "visualize" y hay datos previos:

```python
# Orchestrator reconstruye geo_data desde memoria + cache
if intent == "visualize" and memory.last_query_result:
    qr = memory.last_query_result
    rebuilt = {
        "count": qr.feature_count,
        "service_url": qr.service_url,
        "definition_expression": qr.definition_expression,
        "visualization_field": qr.visualization_field,
        "field_statistics": qr.field_statistics or {},
        "features": [],                    # Vacio (no re-consulta)
        "metadata": {"geometry_type": ""}, # Se llena desde cache
        "display_field": "",               # Se llena desde cache
        "field_aliases": {},               # Se llena desde cache
    }
    # Enriquecer con metadata cacheada
    cached_meta = memory.get_cached_metadata(qr.service_url)
    if cached_meta:
        rebuilt["metadata"]["geometry_type"] = cached_meta.get("geometryType", "")
        rebuilt["display_field"] = cached_meta.get("displayField", "")
        rebuilt["field_aliases"] = {f["name"]: f.get("alias", f["name"]) for f in cached_meta.get("fields", [])}
```

---

## Resumen de Comunicacion

| De | A | Via | Datos |
|----|---|-----|-------|
| WebSocket | Orchestrator | `process_user_message()` | user_message, session_id, arcgis_token, session_context |
| Orchestrator | Planner | `plan()` | user_message, memory, session_context |
| Orchestrator | Executor | `execute()` | user_message, plan_parameters, memory, arcgis_token, session_context |
| Orchestrator | Visualizer | `visualize()` | user_message, plan_parameters, memory, geo_data, session_context |
| Executor -> Visualizer | Via Orchestrator | geo_data | features, stats, metadata, hints |
| Planner -> Executor | Via Orchestrator | plan_parameters | layer_type, filter_hint, visualization_hint |
| Todos | Todos | SharedMemory | decisions, cache, last_query_result, messages |
| Backend | Frontend | WebSocket events | narration, actions, visualization, data, clarification |
| Frontend | Backend | WebSocket events | messages, sync_*, clarification_response, ping |

---

## Diagnostico (Febrero 2026)

### Estado del Documento: ACTUALIZADO
- Flujo actualizado a LangGraph StateGraph (nodos + routing condicional)
- MessageBus y bus.py marcados como LEGACY / eliminado
- Streaming actualizado a `get_stream_writer()` nativo de LangGraph
- Nombres de agentes actualizados a canonicos (executor/visualizer)
- Diagrama de secuencia refleja `astream(stream_mode=["custom", "values"])`

### Estado de la Comunicacion: BUENO

| Componente | Estado | Nota |
|------------|--------|------|
| LangGraph StateGraph flow | BUENO | Nodos + routing condicional funcionan bien |
| Streaming dual mode | BUENO | custom (progress) + values (state) eficiente |
| Paso de datos via PipelineState | BUENO | TypedDict con tipos claros entre nodos |
| SharedMemory como canal | BUENO | Decisiones, cache, last_query_result |
| WebSocket events | BUENO | 7 tipos de eventos bien definidos |
| Sync events (frontend->backend) | BUENO | 6 tipos de sync con facade |
| Clarification flow | PARCIAL | Backend envia opciones pero frontend no tiene UI modal |
| Re-planificacion | BUENO | _replan_and_retry + _retry_zero_results en graph.py |
| MessageBus (protocol.py) | LEGACY | Existe en codigo pero nunca se usa — considerar eliminar |

### Areas de Mejora
1. **Clarification UI incompleta**: Backend envia ClarificationPayload con opciones estructuradas pero frontend lo convierte a narracion texto — no hay modal interactivo
2. **MessageBus codigo muerto**: `MessageBus` en protocol.py nunca se instancia — eliminar o implementar
3. **No hay rate limiting** en WebSocket entrante — vulnerable a flood
4. **Pending message race condition**: 100ms delay para enviar mensaje pendiente puede fallar si sesion no registrada aun
5. **Narration filtering fragil**: Frontend filtra por strings hardcodeados en espanol (`'Procesando'`, `'completada'`) — se rompe si backend cambia formato
