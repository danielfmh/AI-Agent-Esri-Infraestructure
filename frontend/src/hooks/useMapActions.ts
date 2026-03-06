/**
 * Hook for executing agent actions on the map.
 *
 * Thin dispatcher that delegates to specialized hooks:
 * - useCamera: camera movement, zoom, abort control
 * - useLayerActions: FeatureLayer CRUD, markers, symbology
 * - rendererUtils: pure functions for symbol/renderer building
 */

import { useCallback } from 'react'
import type SceneView from '@arcgis/core/views/SceneView'
import type { AgentAction } from '../types/agent'
import type { SpotlightData } from '../types/agent'
import { useAgentStore } from '../stores/agentStore'
import { logger } from '../utils/logger'
import { useCamera } from './useCamera'
import { useLayerActions } from './useLayerActions'

interface SyncCallbacks {
  syncLayerAdded?: (
    layerId: string,
    layerTitle: string,
    serviceUrl: string,
    definitionExpression?: string,
    rendererType?: string
  ) => void
  syncLayerRemoved?: (layerId: string) => void
  syncLayersCleared?: () => void
}

interface UseMapActionsOptions {
  sceneView: SceneView | null
  syncCallbacks?: SyncCallbacks
}

export function useMapActions({ sceneView, syncCallbacks }: UseMapActionsOptions) {
  const {
    executeCameraMove,
    zoomToExtent,
    executeZoomToLayerExtent,
  } = useCamera(sceneView)

  const {
    featureLayersRef,
    executeAddMarker,
    executeClearMarkers,
    executeSetSymbology,
    executeAddFeatureLayer,
    executeClearFeatureLayers,
  } = useLayerActions({
    sceneView,
    syncCallbacks,
    zoomToExtent,
  })

  // Main action executor - dispatches to the appropriate handler
  const executeAction = useCallback((action: AgentAction) => {
    logger.log('Executing action:', action.type, action.payload)

    switch (action.type) {
      case 'camera_move':
        return executeCameraMove(action.payload)

      case 'add_marker':
        return executeAddMarker(action.payload)

      case 'clear_markers':
        return executeClearMarkers(action.payload)

      case 'set_symbology':
        return executeSetSymbology(action.payload)

      case 'add_feature_layer':
        return executeAddFeatureLayer(action.payload)

      case 'clear_feature_layers':
        return executeClearFeatureLayers(action.payload)

      case 'highlight':
        {
          const { object_ids, layer_type: hlLayerType } = (action.payload || {}) as any
          if (!sceneView || !object_ids?.length) break

          let hlLayer: __esri.FeatureLayer | undefined
          featureLayersRef.current.forEach((layer, layerId) => {
            if (!hlLayerType || layerId.includes(hlLayerType)) {
              hlLayer = layer
            }
          })

          if (hlLayer) {
            sceneView.whenLayerView(hlLayer).then((layerView: any) => {
              if ((layerView as any).__highlight) {
                (layerView as any).__highlight.remove()
              }
              const handle = layerView.highlight(object_ids)
              ;(layerView as any).__highlight = handle
              logger.log(`Highlighted ${object_ids.length} features`)
            }).catch((err: any) => {
              logger.warn('Could not highlight features:', err)
            })
          }
        }
        break

      case 'zoom_to':
      case 'zoom_to_extent':
      case 'zoom_to_layer':
        return executeZoomToLayerExtent(action.payload, featureLayersRef)

      case 'show_spotlight':
        logger.log('Show spotlight:', action.payload)
        useAgentStore.getState().setSpotlightData(action.payload as unknown as SpotlightData)
        break

      default:
        logger.warn('Unknown action type:', action.type)
    }
  }, [executeCameraMove, executeAddMarker, executeClearMarkers, executeSetSymbology, executeAddFeatureLayer, executeClearFeatureLayers, executeZoomToLayerExtent, featureLayersRef, sceneView])

  return {
    executeAction,
    executeCameraMove,
    executeAddMarker,
    executeClearMarkers,
    executeSetSymbology,
    executeAddFeatureLayer,
    executeClearFeatureLayers,
    executeZoomToLayerExtent: (payload: any) => executeZoomToLayerExtent(payload, featureLayersRef),
  }
}
