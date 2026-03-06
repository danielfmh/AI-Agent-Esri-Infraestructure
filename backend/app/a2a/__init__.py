"""A2A (Agent-to-Agent) Architecture Module.

================================================================================
                     ARQUITECTURA A2A - DOCUMENTACIÓN PRINCIPAL
================================================================================

## OBJETIVO DEL SISTEMA

Este módulo implementa una arquitectura A2A de agentes orquestados por
LangGraph (StateGraph). Los agentes trabajan juntos para procesar
solicitudes de usuarios relacionadas con visualización de datos geoespaciales
en ArcGIS. El runtime LLM es OpenAI SDK (AsyncAzureOpenAI / AsyncOpenAI).

## PRINCIPIOS FUNDAMENTALES

### 1. NO HARDCODEAR - LLM DECIDE TODO

    ╔═══════════════════════════════════════════════════════════════════════╗
    ║  CRÍTICO: El LLM toma TODAS las decisiones. NO usar condicionales    ║
    ║  hardcodeados para zoom, colores, buffer, campos, umbrales, etc.     ║
    ╚═══════════════════════════════════════════════════════════════════════╝

    PROHIBIDO (hardcoding):
    ```python
    # ❌ MAL - Lógica hardcodeada
    if count < 20:
        zoom = 15
    elif count < 100:
        zoom = 10
    else:
        zoom = 5

    # ❌ MAL - Colores fijos
    colors = {"alto": "red", "medio": "yellow", "bajo": "green"}
    ```

    CORRECTO (LLM decide):
    ```python
    # ✅ BIEN - LLM decide basado en contexto
    decision = await self.llm_structured(
        system_prompt,
        f"Features: {count}, Extent: {extent}, User intent: {intent}"
    )
    zoom = decision["camera"]["zoom"]
    colors = decision["renderer"]["colors"]
    ```

    El LLM recibe:
    - Estadísticas de datos (NO datos crudos)
    - Contexto del usuario
    - Metadata del servicio ArcGIS
    - Historial de conversación

    El LLM decide:
    - Nivel de zoom
    - Tipo de renderer (simple, class-breaks, unique-value)
    - Colores y gradientes
    - Tamaño de símbolos
    - Campos para visualización
    - Clustering habilitado/deshabilitado
    - Buffer para queries espaciales
    - Límites de registros

### 2. AGENTES PROACTIVOS

    Los agentes NO son reactivos pasivos. Deben:

    ✓ SUGERIR visualizaciones apropiadas
    ✓ OFRECER alternativas cuando algo falla
    ✓ PREGUNTAR cuando la solicitud es vaga
    ✓ GENERAR insights sobre los datos
    ✓ ANTICIPAR necesidades del usuario

    Ejemplo de proactividad:
    ```
    Usuario: "Muéstrame incidentes"

    Respuesta PASIVA (❌): "Aquí están los 500 incidentes."

    Respuesta PROACTIVA (✅): "Encontré 500 incidentes. He aplicado
    colores por severidad - los rojos son críticos. ¿Quieres filtrar
    por fecha o tipo?"
    ```

### 3. PREGUNTAS DE CLARIFICACIÓN

    Cuando la solicitud del usuario es ambigua, el sistema PREGUNTA en
    lugar de adivinar mal:

    ```python
    # Si usuario dice "muéstrame datos" sin especificar:
    return {
        "needs_clarification": True,
        "clarification": {
            "message": "¿Qué datos quieres ver?",
            "options": ["Incidentes", "Hospitales", "Infraestructura"],
        }
    }
    ```

### 4. ESTADÍSTICAS, NO DATOS CRUDOS

    NUNCA pasar todos los features al LLM. Una capa puede tener 100,000+
    elementos. El LLM recibe DataSummaryForLLM:

    ```python
    summary = DataSummaryForLLM(
        total_features=50000,
        field_statistics={"poblacion": {"min": 100, "max": 50000}},
        categorical_values={"tipo": ["A", "B", "C"]},  # Max 15 valores
        sample_features=[...],  # Max 3 features de muestra
    )
    ```

## ARQUITECTURA DE AGENTES

```
┌─────────────────────────────────────────────────────────────────────────┐
│                         WebSocket Handler                                │
│  (api/websocket.py) - Entrada de mensajes del frontend                  │
└─────────────────────────────────┬───────────────────────────────────────┘
                                  │
                                  ▼
┌─────────────────────────────────────────────────────────────────────────┐
│                        OrchestratorAgent                                 │
│  - Punto de entrada principal                                            │
│  - Coordina ejecución de agentes                                         │
│  - Gestiona ciclo de vida del request                                    │
└─────────────────────────┬───────────────────────────────────────────────┘
                          │
        ┌─────────────────┼─────────────────┐
        │                 │                 │
        ▼                 ▼                 ▼
┌───────────────┐ ┌───────────────┐ ┌───────────────┐
│ PlannerAgent  │ │ ExecutorAgent │ │VisualizerAgent│
│               │ │               │ │               │
│ • Analiza     │ │ • Queries     │ │ • Renderer    │
│   intención   │ │   ArcGIS      │ │ • Cámara      │
│ • Clarifica   │ │ • Estadísticas│ │ • Simbología  │
│ • Plan multi- │ │ • Filtros     │ │ • Insights    │
│   step        │ │   dinámicos   │ │               │
└───────────────┘ └───────────────┘ └───────────────┘
        │                 │                 │
        └─────────────────┴─────────────────┘
                          │
                          ▼
┌─────────────────────────────────────────────────────────────────────────┐
│                         SharedMemory                                     │
│  • decision_history    • conversation                                    │
│  • service_cache       • layer_state                                     │
│  • reasoning_chain     • user_preferences                                │
└─────────────────────────────────────────────────────────────────────────┘
```

## COMPONENTES DEL MÓDULO

- **protocol.py**: Tipos de mensajes A2A y estructuras de clarificación
- **memory.py**: SharedMemory, AgentDecision, DataSummaryForLLM
- **registry.py**: AgentRegistry, AgentDescriptor, AgentContext, AgentResult
- **base_agent.py**: Clase base abstracta para todos los agentes
- **agents/**: Implementaciones de agentes específicos

## USO

```python
from app.a2a.agents import OrchestratorAgent
from app.api.websocket import create_agent_registry
from app.services.llm import create_llm_provider

llm = create_llm_provider(settings)
registry = create_agent_registry(llm)
orchestrator = OrchestratorAgent(llm, registry)

result = await orchestrator.process_user_message(
    user_message="Muéstrame los incidentes por severidad",
    session_id="session-123",
    arcgis_token="...",
)
```

## RECORDATORIO PARA FUTURAS MODIFICACIONES

    ╔═══════════════════════════════════════════════════════════════════════╗
    ║  Al modificar este código, NUNCA agregar:                            ║
    ║  - Umbrales numéricos fijos (zoom, buffer, conteos)                  ║
    ║  - Mapeos de colores hardcodeados                                     ║
    ║  - Condicionales basados en nombres de campos                        ║
    ║  - Lógica "if tipo == X then renderer = Y"                           ║
    ║                                                                       ║
    ║  SIEMPRE delegar estas decisiones al LLM con contexto adecuado.      ║
    ╚═══════════════════════════════════════════════════════════════════════╝
"""

from .memory import SharedMemory, AgentDecision, DataSummaryForLLM
from .base_agent import BaseA2AAgent
from .registry import AgentRegistry, AgentDescriptor, AgentContext, AgentResult
from .graph import PipelineState, build_agent_graph

__all__ = [
    "SharedMemory",
    "AgentDecision",
    "DataSummaryForLLM",
    "BaseA2AAgent",
    "AgentRegistry",
    "AgentDescriptor",
    "AgentContext",
    "AgentResult",
    "PipelineState",
    "build_agent_graph",
]
