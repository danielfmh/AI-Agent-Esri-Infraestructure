# Documentacion del Sistema A2A

## Indice

### Arquitectura General
- **[ARQUITECTURA_A2A.md](./ARQUITECTURA_A2A.md)** - Vision general del sistema, agentes, flujos, renderers, guardrails y principios

### Componentes Especificos
- **[MEMORIA_COMPARTIDA.md](./MEMORIA_COMPARTIDA.md)** - SharedMemory, caching (TTL 300s), historial de decisiones, multi-turn context
- **[COMUNICACION_AGENTES.md](./COMUNICACION_AGENTES.md)** - Comunicacion entre agentes, paso de datos, geo_data completo, WebSocket events
- **[MANEJO_ERRORES.md](./MANEJO_ERRORES.md)** - Errores, fallbacks, guardrails programaticos, re-planificacion, casos edge

---

## Quick Start

### Entender el Flujo (LangGraph)
```
Usuario -> WebSocket -> Orchestrator (LangGraph wrapper)
                            |
                        StateGraph.astream()
                            |
            init -> planner -> executor -> visualizer -> finalize
                       |           |                        ^
                       |           +-- (error) -> finalize -+
                       +-- visualizer_only -> finalize -> END
                       +-- (greeting/help) -> END
```

### Principio Fundamental
```
NO HARDCODEAR
LLM DECIDE TODO (zoom, colores, filtros, renderers, tilt, heading, simbolos)
```

### Archivos Clave
```
backend/app/a2a/
|-- graph.py              # LangGraph StateGraph, PipelineState, nodos, routing condicional
|-- registry.py           # AgentRegistry, AgentDescriptor, AgentContext, AgentResult
|-- base_agent.py         # Clase base: llm_structured(), extract_json(), record_decision()
|-- memory.py             # SharedMemory, QueryResult, DataSummaryForLLM, MemoryStore
|-- protocol.py           # A2AMessage, MessageType, ClarificationRequest
|-- structured_output.py  # Schemas de structured output
|-- agents/
|   |-- orchestrator.py   # Wrapper LangGraph: lazy graph build, dual stream mode
|   |-- planner.py        # Analiza intencion, genera plan, clarificacion, multi-turn
|   |-- executor.py       # Queries ArcGIS, WHERE via LLM, stats, GROUP BY, retry
|   +-- visualizer.py     # Renderers, camara, spotlight, guardrails de simbolos
+-- prompts/
    |-- planner.txt       # System prompt del Planner
    |-- consultor.txt     # System prompt del Executor
    +-- visualizador.txt  # System prompt del Visualizer
```

### Archivos Relacionados (fuera de a2a/)
```
api/websocket.py                     # WebSocket handler, AgentRegistry setup, streaming
services/session_facade.py           # Facade unificada: auth + session + registry
services/session_manager.py          # Conversation history, layer state, map view
services/arcgis/service_registry.py  # DynamicServiceRegistry desde WebMap
shared/constants.py                  # SYSTEM_FIELDS, MAX_*, timeouts
```

---

## Intents del Sistema

| Intent | Agentes | Descripcion |
|--------|---------|-------------|
| `query` | executor | Solo consulta de datos |
| `visualize` | visualizer | Re-visualizar datos existentes (sin re-consultar) |
| `both` / `query_and_visualize` | executor + visualizer | Consultar y visualizar |
| `analyze` | executor + visualizer | GROUP BY analytics |
| `navigate` | visualizer | Mover camara |
| `greeting` | (ninguno) | Saludo |
| `help` | (ninguno) | Ayuda del sistema |

**Nota:** Los nombres canonicos de agentes son `"executor"` y `"visualizer"` (ingles). Aliases `"consultor"` y `"visualizador"` son soportados via `AgentRegistry.resolve_alias()`.

---

## Renderers Soportados

| Tipo | Uso | Restricciones |
|------|-----|---------------|
| `simple` | Todos con mismo simbolo | Ninguna |
| `class-breaks` | Rangos numericos | Requiere campo numerico |
| `unique-value` | Color por categoria | NO usar en campo filtrado |
| `heatmap` | Densidad | SOLO esriGeometryPoint |

Visual variables combinables: `size`, `color`, `opacity`

---

## Constantes Clave (shared/constants.py)

| Constante | Valor | Proposito |
|-----------|-------|-----------|
| `SYSTEM_FIELDS` | 14 campos | Campos ArcGIS a ignorar (OBJECTID, SHAPE, SHAPE__Length, etc.) |
| `SYSTEM_FIELDS_LOWER` | derivado | Version lowercase para comparaciones case-insensitive |
| `DEFAULT_CRS_WKID` | 4326 | Sistema de referencia WGS84 |
| `MAX_RECORD_COUNT` | 2000 | Limite maximo de registros por query |
| `MAX_CATEGORICAL_FIELDS` | 15 | Campos string a consultar valores unicos |
| `MAX_DISTINCT_VALUES` | 15 | Valores unicos max por campo |
| `MAX_NUMERIC_FIELDS_FOR_STATS` | 5 | Campos para stats (evita URL larga 404) |
| `MAX_FIELDS_PER_FEATURE_SUMMARY` | 8 | Campos en resumenes para LLM |
| `MAX_QUERY_RETRIES` | 1 | Reintentos con LLM autocorreccion |
| `MAX_REFLECTION_ITERATIONS` | 2 | Iteraciones de reflexion (ReAct pattern) |
| `HTTP_TIMEOUT_SECONDS` | 60.0 | Timeout HTTP por defecto |
| `HTTP_RETRY_ATTEMPTS` | 3 | Reintentos para requests HTTP fallidos |
| `HTTP_RETRY_DELAY` | 1.0 | Delay base entre reintentos (segundos) |

---

## Logging

### Ver logs detallados
```bash
# Nivel INFO (default)
uvicorn app.main:app --reload

# Nivel DEBUG (mas detalle)
LOG_LEVEL=DEBUG uvicorn app.main:app --reload
```

### Formato de logs
```
[Agente] ========================================
[Agente] OPERATION: descripcion
[Agente] Calling LLM...
[Agente] RESULT: resumen
[Agente] ========================================
```

---

## Debugging Tips

### 1. Ver que decidio el Planner
```
[Planner] PLAN RESULT:
[Planner]    Intent: both
[Planner]    Agents: ['executor', 'visualizer']
[Planner]    Confidence: 0.85
```

### 2. Ver query ejecutada
```
[Executor] QUERY DECISION RESULT:
[Executor]    WHERE: tipo_de_pr = 'Publica'
[Executor]    ORDER BY: poblacion DESC
[Executor]    LIMIT: 10
[Executor]    visualization_field: tipo_de_pr
```

### 3. Ver visualizacion elegida
```
[Visualizer] VISUALIZATION DECISION RESULT:
[Visualizer]    Renderer type: unique-value
[Visualizer]    Renderer field: tipo_de_pr
[Visualizer]    Elevation: relative-to-ground
```

### 4. Verificar memoria compartida
```python
from app.a2a.memory import get_memory_store

memory = get_memory_store().get_or_create(session_id)
print(memory.last_query_result)          # Ultimo resultado
print(memory.decision_history[-1])        # Ultima decision
print(memory.get_last_visualization_context())  # Contexto multi-turn
print(memory.get_cached_metadata(url))    # Metadata cacheada
```

### 5. Verificar guardrails
```
[Executor] GUARDRAIL: filter_hint is empty but LLM produced WHERE=...
[Visualizer] GUARDRAIL: Heatmap invalid for polygon, falling back to simple
[Visualizer] GUARDRAIL: Forcing relative-to-ground for Point geometry
```

---

## Preguntas Frecuentes

### Por que el LLM decide X?
Revisa el prompt en `prompts/*.txt`. Los prompts contienen guias que el LLM interpreta con el contexto de datos.

### Por que no usa el campo que pedi?
El LLM recibe la lista de campos reales del servicio. Si el campo no existe, elige otro. El `visualization_field` del Executor mapea el hint del Planner a un campo real.

### Por que pide clarificacion?
El Planner decide si la solicitud es suficientemente clara. Si dice solo "datos" sin contexto, pide mas informacion via `needs_clarification`.

### Por que re-consulta si ya tenia datos?
Solo re-consulta si el intent es `query` o `both`. Si es `visualize`, reusa datos de `memory.last_query_result` + metadata cache.

### Como agrego un nuevo agente?
1. Crear archivo en `agents/nuevo_agente.py`
2. Heredar de `BaseA2AAgent`, implementar `run()` (adapter) y metodo principal
3. Crear prompt en `prompts/nuevo_agente.txt`
4. Registrar en `websocket.py:create_agent_registry()` con `registry.register(agent, descriptor)`
5. Agregar nodo en `graph.py:build_agent_graph()` con routing condicional
6. Agregar alias si necesario: `registry.add_alias("nombre_es", "nombre_en")`
7. Exportar en `agents/__init__.py`

### Que pasa si Azure filtra el contenido?
`base_agent.py` detecta `content_filter` error y reintenta con contexto reducido (strip de conversation_history y map_context). Si aun falla, Orchestrator muestra mensaje limpio al usuario.

---

## Diagnostico (Febrero 2026)

### Estado General: BUENO con areas de mejora

| Componente | Estado | Nota |
|------------|--------|------|
| graph.py (583 lineas) | BUENO | Sin tests de routing; considerar separar nodos |
| registry.py (101 lineas) | BUENO | Bien dimensionado |
| orchestrator.py (215 lineas) | BUENO | `_extract_result()` deberia ser modulo compartido |
| planner.py (286 lineas) | BUENO | Ambiguedad multi-turn depende 100% del LLM |
| executor.py (997 lineas) | **NECESITA REFACTOR** | Archivo mas largo — dividir en 3 modulos |
| visualizer.py (882 lineas) | **NECESITA REFACTOR** | Segundo mas largo — dividir en 3 modulos |
| base_agent.py (289 lineas) | BUENO | `_extract_json()` duplicada con llm/base.py |
| memory.py (376 lineas) | ACEPTABLE | `cleanup_old_sessions()` es PLACEHOLDER (memory leak) |
| protocol.py (~100 lineas) | BUENO | MessageBus implementado pero no usado |

### Prioridades
1. Refactorizar executor.py → executor_query.py + executor_stats.py + executor_core.py
2. Refactorizar visualizer.py → renderer_builder.py + camera_builder.py + visualizer_core.py
3. Implementar cleanup_old_sessions() (memory leak en produccion)
4. Tests para graph.py routing y renderer building
5. Unificar _extract_json() entre base_agent.py y llm/base.py
