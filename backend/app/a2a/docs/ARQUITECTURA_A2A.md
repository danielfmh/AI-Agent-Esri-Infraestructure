# Arquitectura A2A (Agent-to-Agent) con LangGraph

## Vision General

El sistema A2A es una arquitectura de agentes LLM-driven orquestada por **LangGraph StateGraph** que permite la comunicacion y colaboracion entre 4 agentes especializados para procesar solicitudes de usuarios relacionadas con datos geoespaciales ArcGIS Enterprise.

La arquitectura sigue un principio claro de separacion:
- **LangGraph** = transito (quien habla, en que orden, bajo que condicion)
- **OpenAI SDK** = piloto (como razona cada nodo cuando es su turno)

```
+---------------------------------------------------------------------------+
|                         WebSocket Handler                                 |
|  (api/websocket.py) - Punto de entrada, create_agent_registry()          |
+------------------------------------+--------------------------------------+
                                     |
                                     v
+---------------------------------------------------------------------------+
|                   ORCHESTRATOR AGENT (LangGraph Wrapper)                  |
|  _get_graph() -> build_agent_graph() -> CompiledStateGraph               |
|  process_user_message_stream() -> astream(["custom", "values"])          |
|                                                                           |
|  +-------------------------------------------------------------------+   |
|  |                    SHARED MEMORY                                   |   |
|  |  * decision_history    * service_metadata_cache (TTL 300s)        |   |
|  |  * conversation        * active_layers                            |   |
|  |  * last_query_result   * user_preferences                         |   |
|  |  * reasoning_chain     * cache_timestamps                         |   |
|  +-------------------------------------------------------------------+   |
|                                                                           |
|  +-------------------------------------------------------------------+   |
|  |                    AGENT REGISTRY                                  |   |
|  |  * register(agent, AgentDescriptor)                               |   |
|  |  * resolve_alias("consultor" -> "executor")                       |   |
|  |  * build_planner_prompt_section()                                 |   |
|  +-------------------------------------------------------------------+   |
|                                                                           |
|  +--------------+  +------------+  +--------------+                      |
|  |   PLANNER    |  |  EXECUTOR  |  |  VISUALIZER  |                      |
|  |              |  |            |  |              |                      |
|  | Analiza      |  | Ejecuta    |  | Crea         |                      |
|  | intencion    |  | queries    |  | simbologia   |                      |
|  | Multi-turn   |  | Stats      |  | Heatmap      |                      |
|  | Clarifica    |  | GROUP BY   |  | Visual vars  |                      |
|  +--------------+  +------------+  +--------------+                      |
+---------------------------------------------------------------------------+
```

---

## Flujo LangGraph (StateGraph)

```
START -> init -> planner --> executor --> visualizer --> finalize -> END
                    |            |                          ^
                    |            +-- (error) -> finalize ---+
                    |
                    +-- visualizer_only --> finalize -> END
                    |
                    +-- (greeting/help/clarification) -> END
```

### Nodos del Grafo

| Nodo | Funcion | Descripcion |
|------|---------|-------------|
| `init` | `init_node()` | Prepara SharedMemory, inyecta session_context |
| `planner` | `_make_planner_node()` | LLM analiza intent, genera plan con parametros |
| `executor` | `_make_executor_node()` | Queries ArcGIS, stats, GROUP BY, retry |
| `visualizer` | `_make_visualizer_node()` | Renderer, camara, colores via LLM |
| `visualizer_only` | `_make_visualizer_only_node()` | Re-visualizar datos cacheados sin re-query |
| `finalize` | `finalize_node()` | Actualiza memoria, genera narracion fallback |

### Funciones de Routing (Conditional Edges)

| Funcion | Entrada | Salidas posibles |
|---------|---------|-------------------|
| `route_after_planner()` | Planner output | `"executor"`, `"visualizer_only"`, `"done"` (END) |
| `route_after_executor()` | Executor output | `"visualizer"`, `"finalize"` |

**Reglas de routing:**
- `greeting` / `help` / `clarification` -> `"done"` (END directo)
- `visualize` con datos previos -> `"visualizer_only"` (skip executor)
- `query` sin visualizer en agents -> executor -> `"finalize"` (skip visualizer)
- `error` en executor -> `"finalize"` (con mensaje de error)
- Todo lo demas -> executor -> visualizer -> finalize

### PipelineState (TypedDict)

```python
class PipelineState(TypedDict):
    # Input
    user_message: str
    session_id: str
    arcgis_token: str
    session_context: dict | None

    # Planner output
    plan: dict | None
    intent: str
    parameters: dict
    agents_to_run: list[str]

    # Pipeline data (acumulado entre agentes)
    pipeline_data: dict

    # Result accumulators
    narration_text: str
    actions: Annotated[list[dict], operator.add]  # Reducer: merge paralelo
    visualization_config: dict | None
    geo_data: dict | None

    # Control flow
    error: str | None
    clarification: dict | None

    # Memory reference (in-process)
    memory: Any  # SharedMemory instance
```

---

## Streaming (get_stream_writer)

Cada nodo del grafo emite eventos de progreso en tiempo real usando `get_stream_writer()` de LangGraph:

```python
from langgraph.config import get_stream_writer

async def executor_node(state: PipelineState) -> dict:
    writer = get_stream_writer()
    writer({"type": "processing", "step": "Consultando datos...", "node": "executor"})
    # ... logica del agente ...
    writer({"type": "data", "count": result.data.get("geo_data", {}).get("count", 0)})
    return out
```

**Consumo en websocket.py:**

```python
final_state = {}
async for mode, data in orchestrator.process_user_message_stream(...):
    if mode == "custom":
        await ws.send_json(data)   # progress events en tiempo real
    elif mode == "values":
        final_state = data          # state snapshots despues de cada nodo
result = _extract_result(final_state)
```

El metodo `process_user_message_stream()` usa `astream(stream_mode=["custom", "values"])` que produce:
- `("custom", {...})` -- eventos de progreso desde `get_stream_writer()` dentro de los nodos
- `("values", {...})` -- snapshots del estado despues de cada nodo (el ultimo es el estado final)

---

## Agent Registry

**Archivo:** `registry.py`

El `AgentRegistry` permite registrar agentes dinamicamente con metadatos descriptivos. Los agentes se registran en `websocket.py:create_agent_registry()`, NO en el Orchestrator.

### Registro de Agentes

```python
# websocket.py
def create_agent_registry(llm: LLMProvider) -> AgentRegistry:
    registry = AgentRegistry()

    registry.register(
        ExecutorAgent(llm),
        AgentDescriptor(
            name="executor",
            description="Ejecuta queries ArcGIS...",
            capabilities=["query", "statistics", "group_by", "spatial_query"],
            input_keys=["plan_parameters", "arcgis_token"],
            output_keys=["geo_data"],
        ),
    )
    registry.register(
        VisualizerAgent(llm),
        AgentDescriptor(
            name="visualizer",
            description="Decide colores, simbolos, zoom, renderer...",
            capabilities=["visualization", "camera", "spotlight", "symbology"],
            input_keys=["geo_data", "plan_parameters"],
            output_keys=["visualization_config", "actions"],
        ),
    )

    # Aliases (espanol -> canonico)
    registry.add_alias("consultor", "executor")
    registry.add_alias("visualizador", "visualizer")

    return registry
```

### Nombres Canonicos de Agentes

| Nombre Canonico | Aliases | Descripcion |
|----------------|---------|-------------|
| `"executor"` | `"consultor"` | Queries ArcGIS, stats, GROUP BY |
| `"visualizer"` | `"visualizador"` | Renderers, camara, simbologia |

La resolucion de aliases se hace via `registry.resolve_alias()` que el Planner usa en `_normalize_plan()`.

### AgentDescriptor

```python
@dataclass
class AgentDescriptor:
    name: str                    # "executor", "visualizer"
    description: str             # Descripcion para el prompt del Planner
    capabilities: list[str]      # ["query", "statistics", "group_by"]
    input_keys: list[str]        # Lo que necesita del pipeline_data
    output_keys: list[str]       # Lo que produce al pipeline_data
    retry_on_error: bool = True  # Si el Orchestrator debe re-planificar si falla
```

### Agregar un Nuevo Agente

1. Crear clase que herede de `BaseA2AAgent` con metodo `run(ctx: AgentContext) -> AgentResult`
2. En `websocket.py:create_agent_registry()`: `registry.register(MiAgente(llm), AgentDescriptor(...))`
3. En `graph.py:build_agent_graph()`: agregar nodo con `_make_mi_agente_node()` + edges
4. Opcionalmente agregar alias: `registry.add_alias("alias_espanol", "nombre_canonico")`

---

## Agentes del Sistema

### 1. Orchestrator Agent

**Archivo:** `agents/orchestrator.py`
**Clase:** `OrchestratorAgent(BaseA2AAgent)`

**Responsabilidad:** Wrapper ligero de LangGraph. Construye el grafo de forma lazy y expone entry points para streaming y no-streaming.

**Metodos principales:**
| Metodo | Descripcion |
|--------|-------------|
| `__init__(llm, registry)` | Recibe LLMProvider y AgentRegistry, resuelve executor/visualizer desde registry |
| `_get_graph()` | Lazy-build del CompiledStateGraph (async). Se construye una sola vez |
| `process_user_message()` | Entry point no-streaming via `graph.ainvoke()` |
| `process_user_message_stream()` | Entry point streaming via `graph.astream(stream_mode=["custom", "values"])` |
| `run(ctx)` | Adapter para AgentRegistry (delega a `process_user_message()`) |

**Flujo:**
1. Recibe mensaje del usuario via WebSocket
2. Construye `PipelineState` inicial con `_build_initial_state()`
3. Ejecuta el grafo LangGraph (lazy-build en primer uso)
4. En modo streaming: `astream(stream_mode=["custom", "values"])` produce tuples `(mode, data)`
5. En modo no-streaming: `ainvoke()` retorna estado final
6. Extrae resultado con `_extract_result(final_state)`

**Manejo de errores:**
- `APIStatusError` con content filter -> mensaje limpio al usuario
- Exception general -> "Lo siento, ocurrio un error procesando tu solicitud"

### 2. Planner Agent

**Archivo:** `agents/planner.py`
**Clase:** `PlannerAgent(BaseA2AAgent)`

**Responsabilidad:** Analiza la intencion del usuario y crea un plan de ejecucion.

**Metodos principales:**
| Metodo | Descripcion |
|--------|-------------|
| `plan()` | Genera plan via una UNICA llamada LLM |
| `_build_context()` | Construye contexto con servicios, conversacion, mapa |
| `_normalize_plan()` | Valida y normaliza el plan (agents, intent, params) |

**Decisiones que toma (via LLM):**
- Intent: query, visualize, both, analyze, navigate, greeting, help
- Agentes necesarios
- Parametros: `layer_type`, `filter_hint`, `limit_hint`, `visualization_hint`, `analyze_hint`, `group_by_field`
- Si pedir clarificacion

**Normalizacion de nombres de agentes:**
```python
# El LLM puede retornar "consultor" o "visualizador" (espanol)
# _normalize_plan() usa registry.resolve_alias() para canonizar:
"consultor"    -> "executor"
"visualizador" -> "visualizer"
```

**Prompt dinamico:** El Planner recibe la seccion de agentes disponibles generada automaticamente por `registry.build_planner_prompt_section()`.

**Multi-turn context:**
- Usa `memory.get_last_visualization_context()` para detectar refinamiento
- Incluye `conversation_history`, `map_context`, `available_services`, `selected_layer_info`

**Output:**
```python
{
    "intent": "query_and_visualize",
    "agents": ["executor", "visualizer"],
    "parameters": {
        "layer_type": "hospitales",
        "filter_hint": "tipo publico",
        "visualization_hint": "por tipo",
        "limit_hint": "no especificado"
    },
    "reasoning": "Usuario quiere ver hospitales publicos",
    "confidence": 0.9
}
```

### 3. Executor Agent

**Archivo:** `agents/executor.py`
**Clase:** `ExecutorAgent(BaseA2AAgent)`

**Responsabilidad:** Ejecuta consultas contra servicios ArcGIS usando LLM para construir queries.

**Metodos principales:**
| Metodo | Descripcion |
|--------|-------------|
| `run(ctx)` | Adapter para AgentRegistry -> delega a `execute()` |
| `execute()` | Entry point - resuelve servicio y delega a `_execute_query()` |
| `_execute_query()` | Pipeline completo de 6 pasos |
| `_get_client()` | Crea ArcGISClient con token |
| `_get_metadata_cached()` | Metadata con cache en SharedMemory (TTL 300s) |
| `_get_categorical_values()` | Valores unicos de campos string (paralelo) |
| `_get_llm_query_decision()` | LLM decide WHERE, ORDER BY, LIMIT, visualization_field |
| `_build_system_prompt()` | Construye system prompt con contexto de sesion |
| `_validate_order_by()` | Valida que ORDER BY field exista en servicio |
| `_execute_spatial_query()` | Query con geocoding + buffer |
| `_execute_regular_query()` | Query con retry + LLM correction |
| `_get_llm_correction()` | LLM corrige WHERE fallido (1 retry) |
| `_get_count_and_stats()` | COUNT + estadisticas en paralelo (5 tipos x N campos) |
| `_get_group_by_stats()` | GROUP BY para intent "analyze" |
| `_extract_filter_field()` | Extrae campo filtrado del WHERE |
| `_transform_response()` | Transforma a formato estandar (25+ campos) |
| `_generate_narration()` | Genera narracion del resultado |
| `_handle_no_service()` | Manejo cuando no se encuentra servicio |

**Pipeline de ejecucion (6 pasos):**
```
1. Metadata (cached 300s)
2. Categorical values (paralelo, max 15 campos)
3. LLM query decision (WHERE, ORDER BY, LIMIT, visualization_field)
4. Ejecutar query (con retry si falla)
5. COUNT + estadisticas en paralelo (5a) + GROUP BY si analyze (5b)
6. Transformar respuesta
```

**Guardrails:**
- **Filter guardrail:** Si `filter_hint` es null/empty pero LLM genero WHERE != "1=1" -> fuerza "1=1"
- **ORDER BY validation:** Verifica que el campo existe en el servicio
- **Top-N OBJECTID filter:** Si `result_record_count < 50` y `< filtered_count` -> agrega `OBJECTID IN (...)` al definition_expression

**Estadisticas ArcGIS (5 tipos por campo numerico):**
- MIN, MAX, AVG, COUNT, SUM
- Maximo `MAX_NUMERIC_FIELDS_FOR_STATS` (5) campos por query

### 4. Visualizer Agent

**Archivo:** `agents/visualizer.py`
**Clase:** `VisualizerAgent(BaseA2AAgent)`

**Responsabilidad:** Crea configuraciones de visualizacion para el frontend usando LLM.

**Metodos principales:**
| Metodo | Descripcion |
|--------|-------------|
| `run(ctx)` | Adapter para AgentRegistry -> delega a `visualize()` |
| `visualize()` | Entry point - genera config de visualizacion |
| `_get_llm_decision()` | LLM decide renderer, camera, insight |
| `_fix_symbol_for_geometry()` | Corrige simbolos para geometria real |
| `_fix_single_symbol()` | Corrige un simbolo individual |
| `_make_symbol()` | Crea simbolo correcto para geometria |
| `_normalize_class_breaks()` | Normaliza formato de class_breaks |
| `_build_visualization()` | Construye config de FeatureLayer |
| `_build_camera_action()` | Construye accion de camara |
| `_build_spotlight()` | Construye datos de spotlight (1 feature) |
| `_build_actions()` | Genera lista de acciones para frontend |
| `_generate_narration()` | Genera narracion con insight del LLM |

---

## Renderers Soportados

### Tipos de Renderer

| Tipo | Uso | Restricciones |
|------|-----|---------------|
| `simple` | Un color para todos | Cualquier geometria |
| `class-breaks` | Rangos numericos | Campo numerico con min/max |
| `unique-value` | Color por categoria | Campo con <=15 valores unicos |
| `heatmap` | Mapa de calor | **SOLO esriGeometryPoint**, >100 features |

### Visual Variables (combinables con cualquier renderer)

| Variable | Descripcion |
|----------|-------------|
| `size` | Tamano proporcional a campo numerico |
| `color` | Gradiente de color por campo numerico |
| `opacity` | Transparencia por campo numerico |

### Correccion de Simbolos

`_fix_symbol_for_geometry()` corrige automaticamente:
- **Puntos** (`esriGeometryPoint`, `esriGeometryMultipoint`) -> `simple-marker` (circle, square, diamond)
- **Lineas** (`esriGeometryPolyline`) -> `simple-line` (width en vez de size)
- **Poligonos** (`esriGeometryPolygon`) -> `simple-fill` (opacity reducida, outline gris)

Se corrigen TODOS los simbolos: top-level, class_breaks, unique_values, default_symbol.

**Heatmap invalido:** Si geometria no es punto -> fallback automatico a `simple`.

---

## Guardrails del Sistema

### Elevation Info por Geometria

| Geometria | Elevation Mode | Razon |
|-----------|---------------|-------|
| **Puntos** | `relative-to-ground` | Permite callout 3D flotante |
| **Poligonos** | `on-the-ground` | Evita que floten |
| **Lineas** | `on-the-ground` | Evita que floten |

Implementado en `visualizer.py:_build_visualization()`:
```python
if "Point" in geometry_type:
    elevation_info = {"mode": "relative-to-ground"}
```

### Filter Guardrail

Si el Planner no envio `filter_hint` (null/empty) pero el LLM invento un WHERE:
```python
if not filter_hint and where_clause != "1=1":
    where_clause = "1=1"  # Forzar sin filtro
```

### Spotlight Zoom

Para resultados unicos, el LLM decide zoom pero con minimo 16:
```python
if spotlight_zoom < 16:
    spotlight_zoom = 18
```

### Filter Field

Si un WHERE filtra por un campo, NO usar unique-value en ese campo (todos tienen el mismo valor).

---

## Re-Planificacion (Error Recovery)

### Flujo de Re-plan (en graph.py)

La re-planificacion esta implementada en `_replan_and_retry()` dentro de `graph.py`, invocada desde el nodo executor:

```
Executor falla
    |
    v
executor_node detecta result.success == False
    |
    v
_replan_and_retry(planner, executor, ctx, failed_result, writer)
    |
    v
Planner.plan() con mensaje de error + solicitud original
    |
    v
Nuevos parametros mas simples
    |
    v
Executor.run() con nuevos parametros
    |
    v
Si aun falla -> error al usuario via finalize
```

### Retry con 0 Resultados (en graph.py)

`_retry_zero_results()` se invoca automaticamente en el nodo executor:

```
Executor retorna 0 features con filtro aplicado
    |
    v
_retry_zero_results() detecta count=0 y filter != "1=1"
    |
    v
Executor.run() con filter_hint=None (broader_params)
    |
    v
Si hay resultados -> usar estos
Si no -> retornar resultado original
```

### Content Filter de Azure

```
LLM call falla por content_filter
    |
    v
base_agent.py detecta "content_filter" en error
    |
    v
Strip de conversation_history y map_context del prompt
    |
    v
Retry con prompt reducido
    |
    v
Si aun falla -> Orchestrator muestra mensaje limpio
```

---

## Session Management (4 Capas)

```
+------------------+  +--------------------+  +-------------------+
|   AuthManager    |  |  SessionManager    |  |   SharedMemory    |
|                  |  |                    |  |   (A2A)           |
| * tokens OAuth   |  | * conversation     |  | * decisions       |
| * refresh        |  |   history (max 12) |  | * reasoning_chain |
| * maps del       |  | * active_layers    |  | * metadata cache  |
|   portal         |  | * map_view         |  |   (TTL 300s)      |
| * selected_map   |  | * DynamicRegistry  |  | * last_query      |
|                  |  | * last_query       |  | * active_layers   |
+--------+---------+  +--------+-----------+  +--------+----------+
         |                      |                       |
         +----------------------+-----------------------+
                                |
                                v
                     +----------+----------+
                     |   SessionFacade     |
                     |                     |
                     | Unifica las 3 capas |
                     | get_valid_token()   |
                     | get_context_for_    |
                     |   agents()          |
                     | store_query_result()|
                     +---------------------+
```

### Sincronizacion SessionState -> SharedMemory

`_inject_session_context()` (ahora en `graph.py`, invocada desde `init_node()`) sincroniza:
- `selected_layer` -> `memory.selected_layer_id` + `update_layer()`
- `available_services` -> `memory.user_preferences["available_services"]`
- `map_context` -> `memory.user_preferences["map_context"]`
- `conversation_history` -> `memory.user_preferences["conversation_history"]`
- `last_query_result` -> `memory.last_query_result` (si no existe)

---

## Memoria Compartida (SharedMemory)

**Archivo:** `memory.py`

### Estructura

```python
@dataclass
class SharedMemory:
    session_id: str

    # Historial de decisiones
    decision_history: list[AgentDecision]
    reasoning_chain: list[str]

    # Cache con timestamps (TTL 300s)
    service_metadata_cache: dict[str, dict]
    cache_timestamps: dict[str, datetime]
    field_statistics_cache: dict[str, dict[str, FieldStats]]

    # Estado de capas
    active_layers: dict[str, LayerState]
    current_extent: Extent | None
    selected_layer_id: str | None

    # Conversacion
    messages: list[ConversationMessage]

    # Resultados
    last_query_result: QueryResult | None
    pending_actions: list[dict]

    # Contexto del usuario
    user_preferences: dict[str, Any]
```

### QueryResult

```python
@dataclass
class QueryResult:
    layer_type: str
    feature_count: int
    definition_expression: str
    service_url: str
    field_statistics: dict | None = None
    data_summary: DataSummaryForLLM | None = None
    visualization_hint: str | None = None
    visualization_field: str | None = None
    renderer_type: str | None = None
    timestamp: datetime = field(default_factory=datetime.now)
```

### Funciones Clave

| Metodo | Descripcion |
|--------|-------------|
| `add_decision()` | Registra decision + agrega a reasoning_chain |
| `add_message()` | Agrega mensaje a conversacion |
| `get_conversation_context()` | Formatea ultimos N mensajes para LLM |
| `cache_service_metadata()` | Guarda metadata con timestamp |
| `get_cached_metadata(url, max_age=300)` | Retorna cache si < 300s |
| `get_last_visualization_context()` | Contexto multi-turn para Planner |
| `get_selected_layer()` | Capa actualmente seleccionada |
| `update_layer()` | Crear/actualizar estado de capa |
| `get_recent_decisions()` | Ultimas N decisiones (filtrable por agente) |

---

## Protocolo de Mensajes A2A

**Archivo:** `protocol.py`

### Tipos de Mensaje

```python
class MessageType(str, Enum):
    REQUEST = "request"
    RESPONSE = "response"
    DELEGATE = "delegate"
    NOTIFY = "notify"
    CLARIFICATION = "clarification"
```

### Estructuras de Datos

| Estructura | Campos | Uso |
|------------|--------|-----|
| `A2AMessage` | type, from_agent, intent, payload, to_agent, id, parent_message_id, timestamp | Mensaje entre agentes |
| `ClarificationQuestion` | question, options, context, required | Pregunta al usuario |
| `ClarificationRequest` | message, questions, partial_understanding, can_skip | Request de clarificacion |
| `PlanStep` | agent, intent, parameters, depends_on | Paso de plan |
| `ExecutionPlan` | intent, steps, reasoning, requires_clarification, clarification | Plan completo |

---

## Intents del Sistema

| Intent | Agentes | Descripcion |
|--------|---------|-------------|
| `query` | executor | Solo consultar datos |
| `visualize` | visualizer | Re-visualizar datos existentes |
| `query_and_visualize` / `both` | executor + visualizer | Consultar y visualizar |
| `analyze` | executor + visualizer | GROUP BY analytics |
| `navigate` | visualizer | Mover camara |
| `greeting` | ninguno | Saludo |
| `help` | ninguno | Ayuda del sistema |

---

## Flujo Completo: "Muestrame el ultimo hospital"

```
+----------------------------------------------------------------------+
| 1. WEBSOCKET recibe: "Muestrame el ultimo hospital"                   |
|    create_agent_registry() -> OrchestratorAgent(llm, registry)        |
+------------------------------------+---------------------------------+
                                     |
                                     v
+----------------------------------------------------------------------+
| 2. ORCHESTRATOR.process_user_message_stream()                         |
|    - Construye PipelineState inicial                                  |
|    - graph.astream(state, stream_mode=["custom", "values"])          |
+------------------------------------+---------------------------------+
                                     |
                                     v
+----------------------------------------------------------------------+
| 3. INIT NODE (graph.py)                                               |
|    - get_memory_store().get_or_create(session_id)                     |
|    - _inject_session_context(memory, session_context)                 |
|    - memory.add_message("user", user_message)                         |
+------------------------------------+---------------------------------+
                                     |
                                     v
+----------------------------------------------------------------------+
| 4. PLANNER NODE (graph.py -> planner.plan())                          |
|    INPUT:  "Muestrame el ultimo hospital"                             |
|    get_stream_writer() -> {"type": "processing", "node": "planner"}  |
|    LLM DECIDE:                                                        |
|      - intent: "both"                                                 |
|      - agents: ["executor", "visualizer"]                             |
|      - parameters.layer_type: "hospitales"                            |
|      - parameters.limit_hint: "1"                                     |
|    GUARDRAIL: _resolve_layer_type() si es frase generica              |
|    ROUTING: route_after_planner() -> "executor"                       |
+------------------------------------+---------------------------------+
                                     |
                                     v
+----------------------------------------------------------------------+
| 5. EXECUTOR NODE (graph.py -> executor.run())                         |
|    INPUT: AgentContext con plan_parameters, user_message               |
|    get_stream_writer() -> {"type": "processing", "node": "executor"} |
|    PASOS:                                                             |
|      1. Metadata del servicio (cached 300s)                           |
|      2. Valores categoricos (paralelo, max 15 campos)                 |
|      3. LLM DECIDE query:                                            |
|         - where_clause: "1=1"                                         |
|         - order_by_fields: "OBJECTID DESC"                            |
|         - result_record_count: 1                                      |
|      4. Ejecutar query ArcGIS                                         |
|      5. COUNT + estadisticas en paralelo                              |
|      6. Transformar respuesta                                         |
|    RETRY: _replan_and_retry() si falla, _retry_zero_results() si 0   |
|    OUTPUT: geo_data con 1 feature, OBJECTID IN filter                 |
|    ROUTING: route_after_executor() -> "visualizer"                    |
+------------------------------------+---------------------------------+
                                     |
                                     v
+----------------------------------------------------------------------+
| 6. VISUALIZER NODE (graph.py -> visualizer.run())                     |
|    INPUT: AgentContext con geo_data (1 feature), user_message          |
|    get_stream_writer() -> {"type": "processing", "node": "visualizer"}|
|    LLM DECIDE:                                                        |
|      - renderer: simple (1 elemento)                                  |
|      - zoom: 19 (spotlight)                                           |
|      - tilt: 70 (dramatico)                                           |
|    DETECTA: is_spotlight = True (1 feature)                           |
|    GUARDRAIL: elevation_info = relative-to-ground (punto)             |
|    OUTPUT: actions [clear, add_layer, camera_move, show_spotlight]     |
+------------------------------------+---------------------------------+
                                     |
                                     v
+----------------------------------------------------------------------+
| 7. FINALIZE NODE (graph.py)                                           |
|    - _update_memory(memory, state) -> last_query_result               |
|    - Narracion = state.narration_text o _generate_narration()         |
|    - memory.add_message("assistant", narration, intent)               |
+------------------------------------+---------------------------------+
                                     |
                                     v
+----------------------------------------------------------------------+
| 8. WEBSOCKET consume stream y envia al frontend:                      |
|    - ("custom", {"type": "processing"}) -> ws.send_json()            |
|    - ("custom", {"type": "data"}) -> ws.send_json()                  |
|    - ("values", final_state) -> _extract_result()                    |
|    Luego envia:                                                       |
|    - type: "narration" + texto                                        |
|    - type: "action" x4 (clear, add_layer, camera_move, spotlight)     |
|    - type: "visualization" (config completa)                          |
|    - type: "data" (count, service, pagination)                        |
|    - type: "complete"                                                 |
+----------------------------------------------------------------------+
```

---

## Principio Fundamental: NO HARDCODING

### PROHIBIDO (Hardcodeado)

```python
if count < 100:
    zoom = 15
elif count < 1000:
    zoom = 10

if layer_type == "hospitales":
    color = [0, 255, 0, 1]
```

### CORRECTO (LLM Decide)

```python
decision = await self.llm_structured(
    system_prompt,
    f"""
    Total elementos: {count}
    Tipo de capa: {layer_type}
    Extension: {extent}
    """
)
zoom = decision["camera"]["zoom"]
color = decision["renderer"]["symbol"]["color"]
```

**El LLM recibe:** contexto completo (metadata, estadisticas, solicitud)
**El LLM decide:** zoom, colores, renderer type, campos, clustering, buffer, tilt, heading

**Solo se hardcodean:** schemas, constantes ArcGIS (SYSTEM_FIELDS), guardrails de seguridad, fallbacks cuando LLM falla.

---

## Constantes Tecnicas (shared/constants.py)

| Constante | Valor | Descripcion |
|-----------|-------|-------------|
| `SYSTEM_FIELDS` | 14 campos | Campos ArcGIS a ignorar (OBJECTID, SHAPE, etc.) |
| `SYSTEM_FIELDS_LOWER` | derivado | Version lowercase para comparaciones case-insensitive |
| `DEFAULT_CRS_WKID` | 4326 | Sistema de referencia WGS84 |
| `MAX_RECORD_COUNT` | 2000 | Limite maximo de registros por query |
| `MAX_CATEGORICAL_FIELDS` | 15 | Campos string para valores unicos |
| `MAX_DISTINCT_VALUES` | 15 | Valores unicos por campo |
| `MAX_NUMERIC_FIELDS_FOR_STATS` | 5 | Campos numericos para estadisticas |
| `MAX_FIELDS_PER_FEATURE_SUMMARY` | 8 | Campos en resumenes para LLM |
| `MAX_QUERY_RETRIES` | 1 | Reintentos con LLM correction |
| `MAX_REFLECTION_ITERATIONS` | 2 | Iteraciones de reflexion (ReAct pattern) |
| `HTTP_TIMEOUT_SECONDS` | 60.0 | Timeout HTTP por defecto |
| `HTTP_RETRY_ATTEMPTS` | 3 | Reintentos para requests HTTP fallidos |
| `HTTP_RETRY_DELAY` | 1.0 | Delay base entre reintentos (segundos) |
| `DEFAULT_GEOCODER_URL` | Esri World | URL del geocodificador por defecto |

---

## Logging y Debugging

### Formato de Logs

```
[Planner] ================================================================
[Planner] PLANNING REQUEST
[Planner] User message: Muestrame el ultimo hospital...
[Planner] Services available: 5
[Planner] LLM Call - System: 2400 chars, User: 150 chars
[Planner] LLM Response: {"intent": "both", ...}
[Planner] PLAN RESULT:
[Planner]    Intent: both
[Planner]    Agents: ['executor', 'visualizer']
[Planner]    Parameters: {"layer_type": "hospitales", ...}
[Planner] ================================================================

[Executor] ================================================================
[Executor] QUERY DECISION REQUEST
[Executor]    User message: Muestrame el ultimo hospital
[Executor]    Service: Hospitales
[Executor] QUERY DECISION RESULT:
[Executor]    WHERE: 1=1
[Executor]    ORDER BY: OBJECTID DESC
[Executor]    LIMIT: 1
[Executor]    Full decision: {...}
[Executor] ================================================================

[Visualizer] ================================================================
[Visualizer] VISUALIZATION DECISION REQUEST
[Visualizer]    Filtered count: 1
[Visualizer]    Geometry type: esriGeometryPoint
[Visualizer]    Applied filter: None
[Visualizer] VISUALIZATION DECISION RESULT:
[Visualizer]    Full decision: {...}
[Visualizer] ================================================================
```

---

## Archivos Clave

| Archivo | Lineas | Descripcion |
|---------|--------|-------------|
| `graph.py` | ~583 | LangGraph StateGraph: PipelineState, nodos, routing condicional, retry helpers, `build_agent_graph()` |
| `registry.py` | ~101 | AgentRegistry: registro dinamico, AgentDescriptor, AgentContext, AgentResult, aliases |
| `base_agent.py` | - | Clase base: `llm_structured()`, `extract_json()`, content filter retry |
| `memory.py` | - | SharedMemory, DataSummaryForLLM, QueryResult, MemoryStore |
| `protocol.py` | - | A2AMessage, MessageType, ClarificationRequest, ExecutionPlan |
| `structured_output.py` | - | Schemas de referencia y color schemes |
| `agents/orchestrator.py` | - | Wrapper LangGraph: `_get_graph()` (lazy), `process_user_message_stream()` |
| `agents/planner.py` | - | Intent analysis, multi-turn, `_normalize_plan()` con `resolve_alias()` |
| `agents/executor.py` | ~997 | Queries ArcGIS, WHERE via LLM, stats, GROUP BY, `run()` adapter |
| `agents/visualizer.py` | ~882 | Renderers, heatmap, visual vars, spotlight, elevation, `run()` adapter |
| `prompts/planner.txt` | - | System prompt del Planner |
| `prompts/consultor.txt` | - | System prompt del Executor |
| `prompts/visualizador.txt` | - | System prompt del Visualizer |

---

## Diagnostico (Febrero 2026)

### Estado del Documento: ACTUALIZADO
- Removidas referencias a bus.py (no existe)
- Agregados graph.py y registry.py (core LangGraph)
- Actualizado flujo a LangGraph StateGraph
- Actualizados nombres de agentes a canonicos (executor/visualizer)
- Actualizado streaming a get_stream_writer() nativo

### Estado de la Arquitectura: BUENO
- LangGraph StateGraph funcional con routing condicional
- Re-planificacion y retry automatico en graph.py
- Streaming dual mode (custom + values) eficiente
- AgentRegistry extensible (agregar agente = 1 register() + 1 nodo)

### Areas de Mejora
1. executor.py (997 lineas) necesita refactor urgente -> 3 modulos
2. visualizer.py (882 lineas) necesita refactor -> 3 modulos
3. No hay timeout global del pipeline (si un nodo cuelga, todo cuelga)
4. No hay tests para funciones de routing en graph.py
