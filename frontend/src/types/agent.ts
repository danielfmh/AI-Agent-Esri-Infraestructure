/**
 * Agent-related type definitions
 */

export interface AgentMessage {
  message: string
  session_id: string
  arcgis_token?: string
}

export interface AgentResponse {
  type: 'narration' | 'action' | 'data' | 'visualization' | 'error' | 'complete' | 'connected' | 'processing' | 'pong' | 'clarification'
  payload: Record<string, unknown>
  timestamp?: number
}

export interface ClarificationPayload {
  message: string
  questions?: Array<{
    question: string
    options: string[]
    context?: string
    required?: boolean
  }>
  partial_understanding?: string
  can_skip?: boolean
}

export interface CameraAction {
  type: 'goto' | 'rotate' | 'zoom'
  target: {
    center?: [number, number]
    zoom?: number
    heading?: number
    tilt?: number
  }
  duration: number
}

export interface MarkerConfig {
  id: string
  type: 'person' | 'incident' | 'alert' | 'info'
  position: {
    longitude: number
    latitude: number
    z?: number
  }
  title: string
  description?: string
  icon?: string
  color: string
  show_callout: boolean
}

export interface SymbologyConfig {
  layer_id?: string
  layer_type?: string
  renderer_type: 'simple' | 'unique-value' | 'class-breaks' | 'heatmap'
  symbol: Record<string, unknown>
  field?: string
  classes?: Array<Record<string, unknown>>
}

export interface SpotlightAttribute {
  label: string
  value: string
  field: string
}

export interface SpotlightData {
  title: string
  attributes: SpotlightAttribute[]
  coordinates: {
    longitude: number
    latitude: number
  }
}

export interface VisualizationConfig {
  camera_action?: CameraAction
  markers: MarkerConfig[]
  symbology?: SymbologyConfig
  highlight_ids?: string[]
  clear_previous?: boolean
  is_spotlight?: boolean
  spotlight_data?: SpotlightData
}

export interface AgentAction {
  type:
    | 'camera_move'
    | 'add_marker'
    | 'remove_marker'
    | 'clear_markers'
    | 'highlight'
    | 'clear_highlight'
    | 'set_symbology'
    | 'show_stats'
    | 'play_audio'
    | 'zoom_to'
    | 'zoom_to_extent'
    | 'zoom_to_layer'
    | 'add_feature_layer'
    | 'clear_feature_layers'
    | 'show_spotlight'
  payload: Record<string, unknown>
}

export interface StatsConfig {
  value: number
  label: string
  unit?: string
  color?: string
  animate?: boolean
}

export interface GeoFeature {
  id: string | number
  geometry: {
    type: string
    coordinates: number[] | number[][] | number[][][]
  }
  attributes: Record<string, unknown>
}

export interface QueryResult {
  features: GeoFeature[]
  count: number
  exceeded_limit?: boolean
  fields?: Array<{ name: string; type: string }>
}

// GP Job progress types (Spatial Analysis)
export interface GPJobProgress {
  jobId: string
  status: 'submitted' | 'executing' | 'succeeded' | 'failed' | 'cancelled'
  progress?: number
  message?: string
}
