/**
 * Hook for synchronizing map state with the backend
 *
 * Keeps the backend informed about:
 * - Map view changes (center, zoom, tilt, heading)
 * - Layer additions and removals
 * - Layer selection (which layer is "active")
 * - Layer filter/renderer changes
 */

import { useEffect, useCallback, useRef } from 'react'
import type SceneView from '@arcgis/core/views/SceneView'

interface UseSyncMapStateOptions {
  sceneView: SceneView | null
  sendMessage: (type: string, payload: any) => void
  debounceMs?: number
  enabled?: boolean
  onUserInteraction?: () => void
}

interface SyncCallbacks {
  syncLayerAdded: (
    layerId: string,
    layerTitle: string,
    serviceUrl: string,
    definitionExpression?: string,
    rendererType?: string
  ) => void
  syncLayerSelected: (layerId: string | null) => void
  syncLayerRemoved: (layerId: string) => void
  syncLayerUpdated: (
    layerId: string,
    updates: {
      definitionExpression?: string
      visible?: boolean
      rendererType?: string
    }
  ) => void
  syncLayersCleared: () => void
}

export function useSyncMapState({
  sceneView,
  sendMessage,
  debounceMs = 500,
  enabled = true,
  onUserInteraction,
}: UseSyncMapStateOptions): SyncCallbacks {
  const timeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const lastSyncRef = useRef<{
    center?: [number, number]
    zoom?: number
    tilt?: number
    heading?: number
  }>({})
  const interactionCalledRef = useRef(false)

  // Sync map view state (debounced)
  useEffect(() => {
    if (!sceneView || !enabled) return

    const handleStationary = (isStationary: boolean) => {
      if (!isStationary) return

      // Clear existing timeout
      if (timeoutRef.current) {
        clearTimeout(timeoutRef.current)
      }

      // Debounce the sync
      timeoutRef.current = setTimeout(() => {
        const center = sceneView.center
        const zoom = sceneView.zoom
        const camera = sceneView.camera

        // Check if values actually changed to avoid unnecessary syncs
        const newCenter: [number, number] = [center.longitude ?? 0, center.latitude ?? 0]
        const lastSync = lastSyncRef.current

        const centerChanged =
          !lastSync.center ||
          Math.abs(lastSync.center[0] - newCenter[0]) > 0.0001 ||
          Math.abs(lastSync.center[1] - newCenter[1]) > 0.0001

        const zoomChanged =
          lastSync.zoom === undefined || Math.abs(lastSync.zoom - zoom) > 0.1

        const tiltChanged =
          lastSync.tilt === undefined ||
          Math.abs(lastSync.tilt - camera.tilt) > 1

        const headingChanged =
          lastSync.heading === undefined ||
          Math.abs(lastSync.heading - camera.heading) > 1

        if (centerChanged || zoomChanged || tiltChanged || headingChanged) {
          sendMessage('sync_map_view', {
            center: newCenter,
            zoom,
            tilt: camera.tilt,
            heading: camera.heading,
          })

          lastSyncRef.current = {
            center: newCenter,
            zoom,
            tilt: camera.tilt,
            heading: camera.heading,
          }
        }
      }, debounceMs)
    }

    // Watch for when the view becomes stationary (user stopped interacting)
    const handle = sceneView.watch('stationary', handleStationary)

    return () => {
      handle.remove()
      if (timeoutRef.current) {
        clearTimeout(timeoutRef.current)
      }
    }
  }, [sceneView, sendMessage, debounceMs, enabled])

  // Watch for user interactions (drag, zoom, rotate) to trigger callback
  useEffect(() => {
    if (!sceneView || !onUserInteraction) return

    // Reset the flag when callback changes
    interactionCalledRef.current = false

    const handleInteraction = () => {
      // Only call once per "session" to avoid spamming
      if (!interactionCalledRef.current) {
        interactionCalledRef.current = true
        onUserInteraction()
      }
    }

    // Watch for drag events
    const dragHandle = sceneView.on('drag', (event) => {
      if (event.action === 'start') {
        handleInteraction()
      }
    })

    // Watch for mouse wheel (zoom)
    const wheelHandle = sceneView.on('mouse-wheel', () => {
      handleInteraction()
    })

    // Watch for double-click (zoom)
    const doubleClickHandle = sceneView.on('double-click', () => {
      handleInteraction()
    })

    // Watch for key events (arrow keys for rotation/tilt)
    const keyDownHandle = sceneView.on('key-down', (event) => {
      const interactionKeys = ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', '+', '-', '=']
      if (interactionKeys.includes(event.key)) {
        handleInteraction()
      }
    })

    return () => {
      dragHandle.remove()
      wheelHandle.remove()
      doubleClickHandle.remove()
      keyDownHandle.remove()
    }
  }, [sceneView, onUserInteraction])

  // Sync layer added
  const syncLayerAdded = useCallback(
    (
      layerId: string,
      layerTitle: string,
      serviceUrl: string,
      definitionExpression?: string,
      rendererType?: string
    ) => {
      if (!enabled) return

      sendMessage('sync_layer_added', {
        layer_id: layerId,
        layer_title: layerTitle,
        service_url: serviceUrl,
        definition_expression: definitionExpression || '1=1',
        renderer_type: rendererType,
      })
    },
    [sendMessage, enabled]
  )

  // Sync layer selected (user clicked on or focused a layer)
  const syncLayerSelected = useCallback(
    (layerId: string | null) => {
      if (!enabled) return

      sendMessage('sync_layer_selected', {
        layer_id: layerId,
      })
    },
    [sendMessage, enabled]
  )

  // Sync layer removed
  const syncLayerRemoved = useCallback(
    (layerId: string) => {
      if (!enabled) return

      sendMessage('sync_layer_removed', {
        layer_id: layerId,
      })
    },
    [sendMessage, enabled]
  )

  // Sync layer updated (filter, visibility, renderer changed)
  const syncLayerUpdated = useCallback(
    (
      layerId: string,
      updates: {
        definitionExpression?: string
        visible?: boolean
        rendererType?: string
      }
    ) => {
      if (!enabled) return

      sendMessage('sync_layer_updated', {
        layer_id: layerId,
        definition_expression: updates.definitionExpression,
        visible: updates.visible,
        renderer_type: updates.rendererType,
      })
    },
    [sendMessage, enabled]
  )

  // Sync all layers cleared
  const syncLayersCleared = useCallback(() => {
    if (!enabled) return

    sendMessage('sync_layers_cleared', {})
  }, [sendMessage, enabled])

  return {
    syncLayerAdded,
    syncLayerSelected,
    syncLayerRemoved,
    syncLayerUpdated,
    syncLayersCleared,
  }
}

export default useSyncMapState
