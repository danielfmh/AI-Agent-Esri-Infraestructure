"""A2A Agents Module.

================================================================================
                        AGENTES A2A - DOCUMENTACIÓN DETALLADA
================================================================================

Este módulo contiene los agentes especializados del sistema A2A. Cada agente
tiene una responsabilidad clara y DEBE seguir los principios de:
- NO HARDCODEAR (LLM decide todo)
- SER PROACTIVO (sugerir, anticipar, informar)
- PEDIR CLARIFICACIÓN cuando sea necesario

================================================================================
                              AGENTES DISPONIBLES
================================================================================

## 1. OrchestratorAgent (orchestrator.py)
   ─────────────────────────────────────
   RESPONSABILIDAD: Punto de entrada y coordinador general.

   FUNCIONES:
   • Recibe mensajes del WebSocket
   • Coordina la ejecución de otros agentes
   • Gestiona el ciclo de vida del request
   • Recopila resultados y formatea respuesta

   FLUJO TÍPICO:
   1. Recibe user_message
   2. Llama a Planner para analizar intención
   3. Si clarificación necesaria → retorna al usuario
   4. Llama a Executor si se necesitan datos
   5. Llama a Visualizer si se necesita visualización
   6. Retorna resultado consolidado

   NO DEBE HARDCODEAR:
   • Rutas de ejecución fijas
   • Orden de agentes (Planner decide)

## 2. PlannerAgent (planner.py)
   ────────────────────────────
   RESPONSABILIDAD: Analizar intención y crear plan de ejecución.

   FUNCIONES:
   • Analiza el mensaje del usuario en contexto
   • Detecta solicitudes vagas → pide clarificación
   • Crea planes de ejecución para downstream agents
   • Mapea lenguaje natural a parámetros ArcGIS

   COMPORTAMIENTO PROACTIVO:
   • Si "muéstrame datos" sin especificar → PREGUNTAR qué datos
   • Si múltiples capas coinciden → OFRECER opciones
   • Si solicitud ambigua → CLARIFICAR antes de ejecutar

   NO DEBE HARDCODEAR:
   • Lista fija de intenciones
   • Mapeos "keyword → layer_type"
   • Reglas de clarificación rígidas

   EJEMPLO DE CLARIFICACIÓN:
   ```python
   return {
       "needs_clarification": True,
       "clarification": {
           "message": "¿Qué capa quieres visualizar?",
           "options": ["Incidentes", "Hospitales", "Rutas"],
           "partial_understanding": "Quieres ver datos en el mapa",
       }
   }
   ```

## 3. ExecutorAgent (executor.py)
   ─────────────────────────────
   RESPONSABILIDAD: Ejecutar queries ArcGIS.

   FUNCIONES:
   • Obtiene metadata de servicios
   • Usa LLM para construir WHERE clauses
   • Ejecuta queries con retry logic
   • Transforma resultados en DataSummaryForLLM

   PRINCIPIO CLAVE - ESTADÍSTICAS, NO DATOS:
   • NUNCA pasar 10,000 features al LLM
   • Obtener: COUNT, MIN, MAX, DISTINCT values
   • Pasar solo 3-5 features de muestra
   • El LLM decide basado en resumen estadístico

   NO DEBE HARDCODEAR:
   • Buffer size (5000m) → LLM decide según contexto
   • Result record count (100) → LLM decide según intent
   • Detección de campos → LLM analiza metadata
   • WHERE clause templates → LLM construye dinámicamente

   COMPORTAMIENTO PROACTIVO:
   • Si query falla → LLM intenta corregir
   • Si 0 resultados → informar y sugerir alternativas
   • Si muchos resultados → advertir y sugerir filtro

## 4. VisualizerAgent (visualizer.py)
   ────────────────────────────────
   RESPONSABILIDAD: Crear configuraciones de visualización.

   FUNCIONES:
   • Recibe DataSummaryForLLM (no features crudos)
   • Usa LLM para decidir renderer, colores, cámara
   • Genera configuración de FeatureLayer
   • Crea insights proactivos sobre los datos

   DECISIONES DEL LLM (NO HARDCODEAR):
   • Tipo de renderer: simple, class-breaks, unique-value
   • Colores y gradientes
   • Nivel de zoom
   • Tilt y heading de cámara
   • Clustering habilitado/deshabilitado
   • Tamaño de símbolos
   • Campos para labels/popups

   ANTES (❌ hardcodeado):
   ```python
   if feature_count < 20:
       zoom = 15
   elif feature_count < 100:
       zoom = 10
   ```

   AHORA (✅ LLM decide):
   ```python
   decision = await self.llm_structured(prompt, context)
   zoom = decision["camera"]["zoom"]
   ```

   COMPORTAMIENTO PROACTIVO:
   • Generar INSIGHT sobre los datos visualizados
   • Sugerir siguiente acción ("¿Quieres filtrar por X?")
   • Explicar la visualización aplicada

   EJEMPLO DE INSIGHT:
   ```
   "Encontré 342 incidentes. Los puntos rojos grandes son
   los de mayor severidad - hay 23 críticos concentrados
   en el sector norte."
   ```

================================================================================
                         COMUNICACIÓN ENTRE AGENTES
================================================================================

Los agentes se comunican via SharedMemory y A2AMessage:

```
Orchestrator
    │
    ├──► Planner.plan(user_message, memory)
    │         └─► Retorna: {intent, agents, parameters}
    │
    ├──► Executor.execute(params, memory)
    │         └─► Retorna: {geo_data: DataSummaryForLLM}
    │
    └──► Visualizer.visualize(geo_data, memory)
              └─► Retorna: {visualization_config, actions, narration}
```

Cada agente registra sus decisiones en memoria:
```python
self.record_decision(
    memory=memory,
    decision_type="query",
    input_context="user asked for incidents by severity",
    output={"where_clause": "severity > 3"},
    reasoning="LLM determined high severity filter"
)
```

================================================================================
                    RECORDATORIO PARA MODIFICACIONES FUTURAS
================================================================================

    ╔═══════════════════════════════════════════════════════════════════════╗
    ║  REGLAS DE ORO AL MODIFICAR AGENTES:                                 ║
    ║                                                                       ║
    ║  1. Si necesitas un valor numérico (zoom, size, count) → LLM decide  ║
    ║  2. Si necesitas elegir colores → LLM decide                         ║
    ║  3. Si necesitas mapear tipo→renderer → LLM decide                   ║
    ║  4. Si la solicitud del usuario es vaga → PREGUNTAR                  ║
    ║  5. Si tienes datos para mostrar → GENERAR INSIGHT                   ║
    ║  6. Si algo falla → SUGERIR ALTERNATIVA                              ║
    ║                                                                       ║
    ║  El único hardcoding permitido es para:                              ║
    ║  • Estructuras de datos (schemas)                                    ║
    ║  • Constantes del protocolo ArcGIS                                   ║
    ║  • Valores por defecto de fallback (cuando LLM falla)               ║
    ╚═══════════════════════════════════════════════════════════════════════╝
"""

from .orchestrator import OrchestratorAgent
from .planner import PlannerAgent
from .executor import ExecutorAgent
from .visualizer import VisualizerAgent
from .spatial_analyst import SpatialAnalystAgent
from ..registry import AgentRegistry, AgentDescriptor, AgentContext, AgentResult

__all__ = [
    "OrchestratorAgent",
    "PlannerAgent",
    "ExecutorAgent",
    "VisualizerAgent",
    "SpatialAnalystAgent",
    "AgentRegistry",
    "AgentDescriptor",
    "AgentContext",
    "AgentResult",
]
