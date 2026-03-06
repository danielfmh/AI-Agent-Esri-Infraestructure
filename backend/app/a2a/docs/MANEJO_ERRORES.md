# Manejo de Errores y Casos Edge

## Filosofia de Manejo de Errores

El sistema A2A sigue estos principios:
1. **Fail gracefully**: Nunca dejar al usuario sin respuesta
2. **Informar claramente**: Mensajes de error utiles, no tecnicos
3. **Intentar recuperarse**: Re-plan, retry, fallbacks
4. **Registrar todo**: Logs detallados para debugging

---

## Errores por Capa

### 1. Errores de LLM

#### LLM no retorna JSON valido

```python
# En base_agent.py
def extract_json(self, text: str) -> dict[str, Any]:
    # Intento 1: Buscar en bloques de codigo
    json_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if json_match:
        text = json_match.group(1)

    # Intento 2: Buscar patron de objeto JSON
    json_match = re.search(r"\{[\s\S]*\}", text)
    if json_match:
        text = json_match.group(0)

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {}  # Dict vacio, agentes usan defaults
```

#### Azure Content Filter

Campos con nombres demograficos (`sexo_m`, `sexo_h`) pueden triggerear el filtro de Azure.

```python
# En base_agent.py
async def llm_structured(self, system_prompt, user_prompt, ...):
    try:
        response = await self.llm.chat(messages, system_prompt=system_prompt)
    except Exception as e:
        if self._is_content_filter_error(e):
            # Retry con contexto reducido
            response = await self._retry_with_reduced_context(system_prompt, user_prompt)
        else:
            raise

@staticmethod
def _is_content_filter_error(error: Exception) -> bool:
    error_str = str(error)
    return "content_filter" in error_str or "content management policy" in error_str

async def _retry_with_reduced_context(self, system_prompt, user_prompt):
    # Strip conversation_history y map_context del prompt (3 patrones)
    reduced_prompt = re.sub(
        r"## Historial de Conversación\n.*?(?=\n## |\Z)", "", system_prompt, flags=re.DOTALL
    )
    reduced_prompt = re.sub(
        r"## Estado del Mapa\n.*?(?=\n## |\Z)", "", reduced_prompt, flags=re.DOTALL
    )
    reduced_prompt = re.sub(
        r"\*\*Historial de conversación reciente:\*\*\n.*?(?=\n\*\*|\n---|\n##|\Z)",
        "", reduced_prompt, flags=re.DOTALL
    )
    return await self.llm.chat(messages, system_prompt=reduced_prompt)
```

**En Orchestrator:** Si aun falla despues del retry:
```python
if "content_filter" in error_str or "content management policy" in error_str:
    result["narration_text"] = (
        "El proveedor de IA filtro esta solicitud por su politica de contenido. "
        "Intenta reformular tu pregunta."
    )
```

#### LLM timeout o error de red

```python
# En visualizer.py - fallback a defaults
try:
    decision = await self.llm_structured(SYSTEM_PROMPT, data_context)
except Exception as e:
    logger.warning(f"LLM decision failed: {e}, using defaults")
    default = copy.deepcopy(DEFAULT_SYMBOLOGY)
    return self._fix_symbol_for_geometry(default, geometry_type)
```

```python
# En executor.py - fallback a query basica
try:
    result = await self.llm_structured(system_prompt, context)
except Exception as e:
    return {
        "where_clause": "1=1",
        "order_by_fields": None,
        "result_record_count": 50,
        "reasoning": f"LLM error: {str(e)}, using defaults",
    }
```

---

### 2. Errores de ArcGIS

#### Query con WHERE clause invalido

```python
# En executor.py - Retry con correccion LLM
async def _execute_regular_query(self, ...):
    for attempt in range(MAX_QUERY_RETRIES + 1):  # MAX_QUERY_RETRIES = 1
        try:
            return await client.query_feature_service(...)
        except ValueError as e:
            if attempt < MAX_QUERY_RETRIES:
                correction = await self._get_llm_correction(
                    error_message=str(e),
                    failed_where=where_clause,
                    fields_info=fields_info,
                    user_message=user_message
                )
                if correction.get("can_fix") and correction.get("corrected_where"):
                    where_clause = correction["corrected_where"]
                    continue
            raise
```

**Ejemplo de correccion:**
```
Error: Campo 'tipo' no existe
LLM analiza: "El campo se llama 'tipo_de_pr', no 'tipo'"
Correccion: WHERE tipo_de_pr = 'Publica'
```

#### Servicio no encontrado (DynamicServiceRegistry)

```python
# En executor.py
def _handle_no_service(self, layer_type, dynamic_registry):
    if dynamic_registry.is_empty():
        return {
            "geo_data": {"features": [], "count": 0, "layer_type": layer_type},
            "narration": "No hay servicios disponibles. Selecciona un mapa del portal primero.",
            "skip_visualization": True,
        }

    available = [c.name for c in dynamic_registry.services.values() if hasattr(c, 'name')]
    return {
        "geo_data": {"features": [], "count": 0, "layer_type": layer_type},
        "narration": f"No encontre '{layer_type}'. Servicios disponibles: {', '.join(available)}.",
        "skip_visualization": True,
    }
```

#### URL demasiado larga (Stats 404)

Si `MAX_NUMERIC_FIELDS_FOR_STATS` campos x 5 stats cada uno genera URL > 2048 chars:
- Se limita a 5 campos numericos (50 params max)
- Si aun falla, `_get_count_and_stats()` captura la excepcion y retorna stats vacias

---

### 3. Errores de Agentes

#### Planner no puede determinar intencion

```python
# En planner.py - defaults seguros
def _normalize_plan(self, plan):
    if "intent" not in plan:
        plan["intent"] = "query"  # Default seguro

    if "agents" not in plan:
        intent = plan["intent"]
        if intent in ("greeting", "help"):
            plan["agents"] = []
        elif intent == "query":
            plan["agents"] = ["consultor"]
        elif intent in ("visualize", "navigate"):
            plan["agents"] = ["visualizador"]
        elif intent in ("analyze", "both"):
            plan["agents"] = ["consultor", "visualizador"]
        else:
            plan["agents"] = ["consultor", "visualizador"]

    if "parameters" not in plan:
        plan["parameters"] = {}

    return plan
```

#### Visualizer recibe datos vacios

```python
# En visualizer.py
async def visualize(self, geo_data, ...):
    if not geo_data:
        return {
            "visualization_config": None,
            "actions": [],
            "narration": "No hay datos para visualizar.",
        }
```

---

## Re-Planificacion Automatica (graph.py)

Con la migracion a LangGraph, la logica de re-planificacion se movio del Orchestrator a
funciones helper en `graph.py` que se invocan desde los nodos del StateGraph.

### Re-plan por Error de Query (`_replan_and_retry`)

```python
# En graph.py - helper function invocada desde el nodo executor
async def _replan_and_retry(state, planner, executor, error_msg):
    # Re-plan: pedir al Planner parametros mas simples
    replan_result = await planner.plan(
        f"La consulta anterior fallo con error: {error_msg}. "
        f"Solicitud original: {state['user_message']}. "
        f"Intenta con parametros mas simples o un filtro mas amplio.",
        state["memory"], state.get("session_context"),
    )
    if not replan_result.get("needs_clarification") and replan_result.get("agents"):
        # Retry con nuevos parametros
        retry_result = await executor.execute(
            user_message=state["user_message"],
            plan_parameters=replan_result.get("parameters", {}),
            ...
        )
        return retry_result
    return None
```

### Retry con 0 Resultados (`_retry_zero_results`)

```python
# En graph.py - helper function invocada desde el nodo executor
async def _retry_zero_results(state, executor, geo_data, parameters):
    applied_filter = geo_data.get("definition_expression", "1=1")
    if applied_filter and applied_filter != "1=1":
        broader_params = {**parameters, "filter_hint": None}
        retry_result = await executor.execute(
            user_message=state["user_message"],
            plan_parameters=broader_params,
            ...
        )
        if retry_result.get("geo_data", {}).get("count", 0) > 0:
            return retry_result["geo_data"]
    return None
```

---

## Guardrails Programaticos

### Filter Guardrail (Executor)

Evita que el LLM invente filtros cuando el Planner no indico ninguno:

```python
# En executor.py
filter_hint = plan_parameters.get("filter_hint")
if not filter_hint and where_clause != "1=1":
    logger.warning(f"GUARDRAIL: filter_hint is empty but LLM produced WHERE={where_clause}")
    where_clause = "1=1"
```

### Heatmap Guardrail (Visualizer)

Heatmap solo funciona con puntos:

```python
# En visualizer.py (_fix_symbol_for_geometry)
if renderer.get("type") == "heatmap":
    if geometry_type != "esriGeometryPoint":
        renderer["type"] = "simple"
        renderer.pop("colorStops", None)
        renderer.pop("radius", None)
        renderer.pop("maxDensity", None)
        renderer.pop("minDensity", None)
    else:
        return decision  # Heatmap valido para puntos, no necesita fix de simbolos
```

### Elevation Guardrail (Visualizer)

```python
# En visualizer.py
if "Point" in geometry_type:
    elevation_info = {"mode": "relative-to-ground"}
# Poligonos y lineas usan default: on-the-ground
```

### Symbol Fix Guardrail (Visualizer)

`_fix_symbol_for_geometry()` corrige TODOS los simbolos incorrectos:
- Top-level symbol del renderer
- Cada break en `class_breaks`
- Cada valor en `unique_values`
- `default_symbol`

Mapa de correcciones:
| Geometria | Simbolo Correcto |
|-----------|-----------------|
| esriGeometryPoint | simple-marker |
| esriGeometryMultipoint | simple-marker |
| esriGeometryPolyline | simple-line |
| esriGeometryPolygon | simple-fill |

Ademas, para non-point geometries desactiva clustering:
```python
if geometry_type != "esriGeometryPoint":
    if decision.get("cluster", {}).get("enabled", False):
        decision["cluster"] = {"enabled": False}
```

### Spotlight Zoom Guardrail

```python
# En visualizer.py
spotlight_zoom = camera_config.get("zoom", 18)
if spotlight_zoom < 16:
    spotlight_zoom = 18  # Minimo zoom 16 para spotlight
```

### ORDER BY Validation (Executor)

```python
# En executor.py
def _validate_order_by(self, order_by_fields, field_names):
    # Verifica que el campo exista en el servicio
    matching = next((f for f in field_names if f.lower() == field_name.lower()), None)
    if not matching:
        logger.warning(f"ORDER BY field '{field_name}' not found, ignoring")
        return None
```

---

## Casos Edge

### 1. Solicitud vaga ("Muestrame datos")

El Planner usa el LLM para decidir si pedir clarificacion:
```python
if plan.get("needs_clarification"):
    return {
        "needs_clarification": True,
        "clarification": {
            "message": plan.get("message"),
            "questions": plan.get("questions", []),
        }
    }
```

### 2. Resultado unico (Spotlight)

```python
# En visualizer.py (_build_visualization)
is_spotlight = len(features) == 1

if is_spotlight and features:
    spotlight_data = self._build_spotlight(features[0], geo_data, camera_action)
    if spotlight_data:
        feature_layer["zoom_to_extent"] = False  # Spotlight controla camara
        coords = spotlight_data.get("coordinates", {})
        if coords.get("longitude") and coords.get("latitude"):
            spotlight_zoom = camera_config.get("zoom", 18)
            if spotlight_zoom < 16:
                spotlight_zoom = 18  # Minimo zoom 16
            camera_action = {
                "type": "goto",
                "target": {
                    "center": [coords["longitude"], coords["latitude"]],
                    "zoom": spotlight_zoom,
                    "tilt": camera_config.get("tilt", 65),
                    "heading": camera_config.get("heading", 0),
                },
                "duration": camera_config.get("duration", 2500),
            }
```

### 3. Top N con OBJECTID filter

"Muestrame los 5 mas importantes" -> result_record_count = 5:
```python
is_top_n = (features and result_record_count < filtered_count and result_record_count < 50)
if is_top_n:
    object_ids = [str(attrs.get(objectid_field)) for feature in features ...]
    oid_filter = f"{objectid_field} IN ({','.join(object_ids)})"
    definition_expression = f"({where_clause}) AND {oid_filter}"
    filtered_count = len(object_ids)  # Actualizar conteo
```

### 4. Campo filtrado no debe ser unique-value

Si WHERE filtra `tipo = 'Publica'`, NO usar unique-value en campo `tipo` (todos tendran el mismo valor):
```python
# En visualizer.py - context para LLM
filter_context = f"""
FILTRO APLICADO: {applied_filter}
CAMPO FILTRADO: {filter_field}
NO uses unique-value en el campo "{filter_field}"
"""
```

### 5. Race condition: set_symbology + add_feature_layer

Si se envian ambos, el layer puede no estar cargado cuando llega set_symbology -> geometryType undefined -> todo se renderiza como punto.

**Solucion:** Solo enviar `set_symbology` cuando NO se agrega nueva capa:
```python
if viz_config.get("symbology") and not adding_layer:
    actions.append({"type": "set_symbology", "payload": symbology_payload})
```

### 6. LLM devuelve strings en vez de numeros

```python
# SIEMPRE convertir valores numericos del LLM
raw_count = query_decision.get("result_record_count", 50)
result_record_count = int(raw_count) if raw_count else 50
```

### 7. SQL escaping

O'Brien -> O''Brien:
```
WHERE nombre = 'O''Brien'
```

---

## Resumen de Fallbacks

| Error | Fallback | Usuario ve |
|-------|----------|-----------|
| LLM no retorna JSON | `{}` + defaults de cada agente | Visualizacion basica |
| LLM timeout | Defaults del agente | "Usando configuracion basica" |
| Azure content filter | Retry con prompt reducido | Resultado normal o mensaje limpio |
| WHERE invalido | LLM corrige (1 retry) | Query corregida o error claro |
| Query falla | Re-plan via graph.py (_replan_and_retry) | Resultado con params simples |
| 0 resultados con filtro | Retry via graph.py (_retry_zero_results) | Datos sin filtrar o "No encontre" |
| Servicio no encontrado | Lista de disponibles | "Disponibles: X, Y, Z" |
| Heatmap en poligono | Fallback a simple | Renderer simple |
| Symbol incorrecto | _fix_symbol_for_geometry | Symbol correcto para geometria |
| Token expirado | Auto-refresh via SessionFacade | Transparente |

---

## Diagnostico (Febrero 2026)

### Estado: BUENO - Guardrails funcionales

| Guardrail | Estado | Ubicacion |
|-----------|--------|-----------|
| Filter guardrail (force 1=1) | FUNCIONAL | executor.py |
| Heatmap -> simple fallback | FUNCIONAL | visualizer.py |
| Elevation por geometria | FUNCIONAL | visualizer.py |
| Symbol fix por geometria | FUNCIONAL | visualizer.py |
| Spotlight zoom minimo 16 | FUNCIONAL | visualizer.py |
| ORDER BY validation | FUNCIONAL | executor.py |
| Content filter retry | FUNCIONAL | base_agent.py |
| Re-plan por error | FUNCIONAL | graph.py (_replan_and_retry) |
| Retry 0 resultados | FUNCIONAL | graph.py (_retry_zero_results) |

### Areas de Mejora
1. Content filter retry solo intenta 1 vez -- podria ser configurable
2. Re-plan no tiene limite de intentos (actualmente 1, hardcodeado)
3. No hay circuit breaker para servicios ArcGIS caidos
4. `_extract_json()` retorna {} silenciosamente en fallo -- deberia loguear warning
