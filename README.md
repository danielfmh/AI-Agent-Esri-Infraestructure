# Agente de IA Geoespacial con ArcGIS

Un agente de inteligencia artificial geoespacial con arquitectura multi-agente A2A (Agent-to-Agent), visualización 3D y procesamiento de lenguaje natural.

## Características

- **Arquitectura A2A**: Sistema multi-agente con Planner, Executor y Visualizer coordinados por un Orchestrator
- **Frontend**: React 18 + TypeScript con ArcGIS Maps SDK v4.34 (SceneView 3D)
- **Backend**: FastAPI con sistema A2A custom (sin LangGraph)
- **LLM**: Azure OpenAI GPT-4 (todas las decisiones vía LLM, sin hardcoding)
- **Visualización 3D**: SceneView con renderers dinámicos (class-breaks, unique-value, heatmap)
- **Multi-Turn**: Contexto conversacional para refinamiento de consultas y visualizaciones
- **Auth**: OAuth2 con ArcGIS Enterprise
- **Servicios Dinámicos**: DynamicServiceRegistry carga capas desde el WebMap del usuario

## Arquitectura

```
┌─────────────────────────────────────────────────────────────────┐
│                     FRONTEND (React + TS + Zustand)              │
├─────────────────────────────────────────────────────────────────┤
│  SceneView 3D  │  Chat Panel    │  Renderers dinámicos          │
│  FeatureLayers │  Narration     │  class-breaks / unique-value  │
│  Popups/Labels │  Progress      │  heatmap / visual variables   │
└─────────────────────────────────────────────────────────────────┘
                              │ WebSocket
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│                     BACKEND (FastAPI + A2A)                      │
├─────────────────────────────────────────────────────────────────┤
│                                                                  │
│  WebSocket ──▶ ORCHESTRATOR                                      │
│                    │                                             │
│                    ▼                                             │
│               PLANNER (LLM)                                      │
│               Analiza intent, genera plan                        │
│                    │                                             │
│           ┌────────┴────────┐                                    │
│           ▼                 ▼                                    │
│      EXECUTOR (LLM)   VISUALIZER (LLM)                          │
│      WHERE clause      Renderer, colores                         │
│      Stats, GROUP BY   Zoom, cámara                              │
│      ArcGIS REST API   Simbología                                │
│                                                                  │
│  ┌──────────────────────────────────────────────────────────┐   │
│  │  SharedMemory: decisions, cache, conversation, context   │   │
│  └──────────────────────────────────────────────────────────┘   │
│                                                                  │
│  ┌──────────────────────────────────────────────────────────┐   │
│  │  SessionFacade: AuthManager + SessionManager + Registry  │   │
│  └──────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────┘
```

### Flujo de Ejecución

```
1. Usuario envía mensaje vía WebSocket
2. Orchestrator → Planner: analiza intención (both/query/visualize/analyze/navigate)
3. Si intent requiere datos → Executor:
   a. Obtiene metadata del servicio (cached)
   b. Obtiene valores únicos de campos categóricos (paralelo)
   c. LLM decide: WHERE clause, ORDER BY, límite, visualization_field
   d. Ejecuta query ArcGIS REST + stats en paralelo
4. Si intent requiere visualización → Visualizer:
   a. LLM decide: renderer type, colores, class breaks, zoom, cámara
   b. Construye config para el frontend (feature_layer + actions)
5. Orchestrator recopila resultados → WebSocket → Frontend
6. Si error → replan automático con parámetros más simples
```

### Principio Central: NO HARDCODEAR

Todas las decisiones de negocio las toma el LLM:
- **Zoom, tilt, heading**: LLM decide según extent y cantidad de features
- **Colores y simbología**: LLM elige paleta según tipo de dato
- **WHERE clause**: LLM construye SQL basado en metadata real del servicio
- **Renderer type**: LLM decide entre simple, class-breaks, unique-value, heatmap
- **Buffer size**: LLM decide según contexto geográfico

El código solo aplica guardrails técnicos (validación de campos, límites de URL, etc).

## Requisitos

- Node.js 18+
- Python 3.11+
- Cuenta de Azure OpenAI
- Acceso a ArcGIS Enterprise con WebMap configurado

## Instalación

### Backend

```bash
cd backend
python -m venv venv
source venv/bin/activate  # En Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
# Editar .env con tus credenciales
uvicorn app.main:app --reload
```

### Frontend

```bash
cd frontend
npm install
cp .env.example .env
# Editar .env con tus credenciales
npm run dev
```

## Configuración

### Variables de Entorno

#### Backend (.env)

```env
# LLM Provider
LLM_PROVIDER=azure

# Azure OpenAI
AZURE_OPENAI_ENDPOINT=https://your-resource.openai.azure.com/
AZURE_OPENAI_API_KEY=your-api-key
AZURE_OPENAI_DEPLOYMENT=gpt-4

# ArcGIS Enterprise
ARCGIS_PORTAL_URL=https://your-portal.domain.com/portal
ARCGIS_CLIENT_ID=your-client-id
ARCGIS_CLIENT_SECRET=your-client-secret
```

#### Frontend (.env)

```env
VITE_API_URL=http://localhost:8000
VITE_WS_URL=ws://localhost:8000
VITE_ARCGIS_PORTAL_URL=https://your-portal.domain.com/portal
VITE_ARCGIS_CLIENT_ID=your-client-id
```

## Uso

1. Abre http://localhost:5173 en tu navegador
2. Inicia sesión con tu cuenta de ArcGIS Enterprise
3. Selecciona un WebMap del portal (las capas se cargan dinámicamente)
4. Usa el chat para interactuar con el agente

### Ejemplos de Comandos

- "Muéstrame los datos de energía" → Consulta + visualización automática
- "Filtra solo los de alta cobertura" → Refinamiento sobre consulta anterior
- "Hazlo en 5 clases" → Re-visualización con parámetros diferentes
- "¿Cuál es la distribución por tipo?" → Análisis GROUP BY con stats
- "Muéstramelo como mapa de calor" → Cambio de renderer
- "Navega a Bogotá" → Solo movimiento de cámara

## Estructura del Proyecto

```
/
├── frontend/                        # React 18 + TypeScript + Zustand
│   ├── src/
│   │   ├── components/
│   │   │   ├── Map/                # SceneView, FeatureLayers
│   │   │   ├── UI/                 # NarrationPanel, Chat
│   │   │   └── Agent/             # Chat interface
│   │   ├── hooks/
│   │   │   ├── useMapActions.ts   # Renderers, highlight, symbology
│   │   │   └── useWebSocket.ts    # WebSocket connection
│   │   ├── stores/                # Zustand state management
│   │   └── services/              # ArcGIS auth, layers
│   └── package.json
│
├── backend/                         # FastAPI + A2A
│   ├── app/
│   │   ├── a2a/                   # Sistema Agent-to-Agent
│   │   │   ├── agents/
│   │   │   │   ├── orchestrator.py  # Coordinador principal
│   │   │   │   ├── planner.py       # Análisis de intent
│   │   │   │   ├── executor.py      # Queries ArcGIS
│   │   │   │   └── visualizer.py    # Configuración visual
│   │   │   ├── prompts/
│   │   │   │   ├── planner.txt      # Prompt del Planner
│   │   │   │   ├── consultor.txt    # Prompt del Executor
│   │   │   │   └── visualizador.txt # Prompt del Visualizer
│   │   │   ├── base_agent.py       # Clase base (LLM calls, JSON extract)
│   │   │   ├── memory.py           # SharedMemory, QueryResult, cache
│   │   │   ├── protocol.py         # A2AMessage, ClarificationRequest
│   │   │   └── bus.py              # MessageBus (async, per-session)
│   │   ├── services/
│   │   │   ├── arcgis/
│   │   │   │   ├── client.py        # ArcGIS REST client + metadata cache
│   │   │   │   ├── service_registry.py # DynamicServiceRegistry
│   │   │   │   └── queries.py       # Buffer geometry helpers
│   │   │   ├── llm/
│   │   │   │   ├── azure.py         # Azure OpenAI provider
│   │   │   │   └── base.py          # LLMProvider interface
│   │   │   ├── session_manager.py   # SessionState, conversation
│   │   │   ├── session_facade.py    # Facade unificada
│   │   │   └── auth_manager.py      # OAuth2 tokens
│   │   ├── shared/
│   │   │   └── constants.py         # SYSTEM_FIELDS, límites técnicos
│   │   ├── api/
│   │   │   ├── websocket.py         # WebSocket handler
│   │   │   └── routes.py            # REST endpoints
│   │   ├── config.py                # Settings (.env)
│   │   └── main.py                  # FastAPI app
│   └── requirements.txt
│
└── docker-compose.yml
```

## Agentes

### Orchestrator
Punto de entrada principal. Recibe mensajes del usuario vía WebSocket, coordina la ejecución de los demás agentes, gestiona re-planificación en caso de errores y mantiene el contexto multi-turn.

### Planner
Analiza la intención del usuario usando LLM. Genera un plan de ejecución con parámetros de alto nivel (layer_type, filter_hint, visualization_hint). NO construye queries SQL — solo describe la intención en lenguaje natural.

### Executor (Consultor)
Ejecuta queries contra servicios ArcGIS REST API. Usa LLM para traducir los hints del Planner a WHERE clauses SQL válidos. Obtiene metadata, valores únicos, estadísticas y transforma los resultados en resúmenes para el Visualizer.

### Visualizer (Visualizador)
Decide la configuración visual completa usando LLM: tipo de renderer, paleta de colores, class breaks, zoom, tilt, heading, popups. Genera la config que el frontend aplica directamente al FeatureLayer.

## API Endpoints

- `GET /health` - Health check
- `WS /api/agent/stream` - WebSocket para streaming (protocolo principal)
- `GET /api/auth/arcgis/login` - Iniciar OAuth
- `GET /api/auth/arcgis/callback` - Callback OAuth
- `GET /api/auth/arcgis/maps` - Listar WebMaps del usuario

## WebSocket Protocol

### Frontend → Backend
| Tipo | Descripción |
|------|-------------|
| `session_id` | Inicialización de sesión |
| `message` | Mensaje del usuario |
| `ping` | Keep-alive |
| `sync_map_view` | Sincronizar estado del mapa |
| `sync_selected_layer` | Sincronizar capa seleccionada |
| `clarification_response` | Respuesta a pregunta de clarificación |

### Backend → Frontend
| Tipo | Descripción |
|------|-------------|
| `connected` | Conexión establecida |
| `processing` | Progreso (step + node) |
| `narration` | Texto narrativo para el usuario |
| `action` | Acciones de mapa (zoom, spotlight) |
| `visualization` | Config de FeatureLayer + renderer |
| `data` | Datos estadísticos |
| `clarification` | Pregunta de clarificación |
| `error` | Error |
| `complete` | Procesamiento terminado |

## Licencia

MIT
