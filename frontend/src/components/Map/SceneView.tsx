/**
 * Main 3D SceneView component using ArcGIS Web Components
 * Uses <arcgis-scene>, <arcgis-legend>, and <arcgis-expand> (non-deprecated)
 */

import { useEffect, useRef, useCallback } from 'react'
import { logger } from '../../utils/logger'
import SceneLayer from '@arcgis/core/layers/SceneLayer'
import GraphicsLayer from '@arcgis/core/layers/GraphicsLayer'
import type SceneView from '@arcgis/core/views/SceneView'

// Import web component definitions (registers custom elements)
import '@arcgis/map-components/dist/components/arcgis-scene'
import '@arcgis/map-components/dist/components/arcgis-expand'
import '@arcgis/map-components/dist/components/arcgis-legend'

// Type for the arcgis-scene element
interface ArcgisSceneElement extends HTMLElement {
  view: SceneView
  basemap: string
  ground: string
  zoom: number
  center: [number, number]
  tilt: number
  heading: number
}

// Declare web component JSX types
declare global {
  namespace JSX {
    interface IntrinsicElements {
      'arcgis-scene': React.DetailedHTMLProps<
        React.HTMLAttributes<HTMLElement> & {
          basemap?: string
          ground?: string
          zoom?: string | number
          center?: string
          tilt?: string | number
          heading?: string | number
          ref?: React.Ref<ArcgisSceneElement>
          className?: string
        },
        HTMLElement
      >
      'arcgis-expand': React.DetailedHTMLProps<
        React.HTMLAttributes<HTMLElement> & {
          position?: string
          expanded?: string | boolean
          className?: string
        },
        HTMLElement
      >
      'arcgis-legend': React.DetailedHTMLProps<
        React.HTMLAttributes<HTMLElement> & {
          className?: string
        },
        HTMLElement
      >
    }
  }
}

interface GeoSceneProps {
  onViewReady?: (view: SceneView) => void
  basemap?: string
}

export function GeoScene({ onViewReady, basemap = 'dark-gray-vector' }: GeoSceneProps) {
  const sceneRef = useRef<ArcgisSceneElement>(null)
  const viewRef = useRef<SceneView | null>(null)
  const initializedRef = useRef(false)
  const onViewReadyRef = useRef(onViewReady)

  // Keep callback ref updated
  onViewReadyRef.current = onViewReady

  const handleViewReady = useCallback((event: Event) => {
    // Prevent double initialization
    if (initializedRef.current) return
    initializedRef.current = true

    const sceneElement = event.target as ArcgisSceneElement
    const sceneView = sceneElement.view

    if (!sceneView) {
      logger.error('SceneView not available')
      return
    }

    viewRef.current = sceneView

    // Configure environment for dark theme (matches --color-bg-primary: #0F0F1A)
    sceneView.environment = {
      background: {
        type: 'color',
        color: [0x0F, 0x0F, 0x1A, 1]
      },
      atmosphere: {
        quality: 'high'
      },
      lighting: {
        type: 'virtual'
      }
    } as unknown as __esri.SceneViewEnvironment

    // Set quality profile
    sceneView.qualityProfile = 'high'

    // Set camera with specific height and tilt
    sceneView.goTo({
      position: {
        longitude: -74.0821,
        latitude: 4.6510,
        z: 3000 // Height in meters
      },
      heading: 30,
      tilt: 70
    }, { duration: 0 }) // Instant, no animation

    // Add 3D buildings layer with transparent grey style
    const buildingsLayer = new SceneLayer({
      url: 'https://basemaps3d.arcgis.com/arcgis/rest/services/OpenStreetMap3D_Buildings_v1/SceneServer',
      popupEnabled: false,
      legendEnabled: false,
      renderer: {
        type: 'simple',
        symbol: {
          type: 'mesh-3d',
          symbolLayers: [{
            type: 'fill',
            material: {
              color: [150, 150, 160, 0.25],
              colorMixMode: 'replace'
            },
            edges: {
              type: 'solid',
              color: [180, 180, 190, 0.6],
              size: 0.5
            }
          }]
        }
      } as unknown as __esri.SimpleRenderer
    })

    sceneView.map?.add(buildingsLayer)

    // Create markers layer for agent
    const markersLayer = new GraphicsLayer({
      id: 'agent-markers',
      title: 'Agent Markers',
      listMode: 'hide'
    })
    sceneView.map?.add(markersLayer)

    logger.log('GeoScene initialized with web components')
    onViewReadyRef.current?.(sceneView)
  }, [])

  // Set up event listener for arcgis-scene
  useEffect(() => {
    const sceneElement = sceneRef.current
    if (!sceneElement) return

    sceneElement.addEventListener('arcgisViewReadyChange', handleViewReady)

    return () => {
      sceneElement.removeEventListener('arcgisViewReadyChange', handleViewReady)
    }
  }, [handleViewReady])

  return (
    <div className="absolute inset-0 calcite-mode-dark">
      <arcgis-scene
        ref={sceneRef}
        basemap={basemap}
        ground="world-elevation"
        center="-74.0821, 4.6510"
        className="calcite-mode-dark"
        style={{ width: '100%', height: '100%' }}
      >
        <arcgis-expand position="top-left" expanded="false" className="calcite-mode-dark">
          <arcgis-legend className="calcite-mode-dark" />
        </arcgis-expand>
      </arcgis-scene>
    </div>
  )
}
