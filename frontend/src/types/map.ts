/**
 * Map-related type definitions
 */

import type SceneView from '@arcgis/core/views/SceneView'
import type Graphic from '@arcgis/core/Graphic'

export interface MapPosition {
  longitude: number
  latitude: number
  z?: number
}

export interface CameraPosition {
  position: MapPosition
  heading: number
  tilt: number
}

export interface ViewExtent {
  xmin: number
  ymin: number
  xmax: number
  ymax: number
  spatialReference: {
    wkid: number
  }
}

export interface BuildingSymbology {
  fillColor: [number, number, number, number]
  edgeColor: [number, number, number, number]
  edgeSize: number
}

export interface CalloutConfig {
  id: string
  position: MapPosition
  title: string
  subtitle?: string
  description?: string
  type: 'person' | 'incident' | 'alert' | 'info'
  color: string
  showLine: boolean
  lineHeight?: number
  avatar?: string
}

export interface MapMarker {
  id: string
  graphic: Graphic
  callout?: HTMLDivElement
}

export interface SceneViewState {
  view: SceneView | null
  isReady: boolean
  extent: ViewExtent | null
  zoom: number
  center: [number, number]
  heading: number
  tilt: number
}

export interface LayerConfig {
  id: string
  url: string
  type: 'feature' | 'scene' | 'tile' | 'vector-tile'
  visible: boolean
  opacity: number
  renderer?: Record<string, unknown>
}
