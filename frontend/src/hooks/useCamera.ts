/**
 * Camera movement hook - handles camera animations, zoom, and abort control.
 *
 * Extracted from useMapActions.ts to keep each module focused.
 */

import { useCallback, useRef } from 'react'
import type SceneView from '@arcgis/core/views/SceneView'
import { logger } from '../utils/logger'

export function useCamera(sceneView: SceneView | null) {
  const cameraAbortControllerRef = useRef<AbortController | null>(null)

  const cancelOngoingCameraAnimation = useCallback(() => {
    if (cameraAbortControllerRef.current) {
      cameraAbortControllerRef.current.abort()
      cameraAbortControllerRef.current = null
    }
  }, [])

  const executeCameraMove = useCallback(async (payload: any, skipIfPending = false) => {
    if (!sceneView) return

    if (skipIfPending && cameraAbortControllerRef.current) {
      logger.log('Skipping camera_move - another camera animation will follow')
      return
    }

    cancelOngoingCameraAnimation()

    const abortController = new AbortController()
    cameraAbortControllerRef.current = abortController

    const { target, duration = 2000 } = payload

    try {
      if (target?.center) {
        let lon: number, lat: number

        if (Array.isArray(target.center)) {
          [lon, lat] = target.center
        } else {
          lon = target.center.longitude
          lat = target.center.latitude
        }

        logger.log(`Moving camera to: ${lon}, ${lat}, zoom: ${target.zoom}`)

        await sceneView.goTo(
          {
            center: [lon, lat],
            zoom: target.zoom || 12,
            tilt: target.tilt || 60,
            heading: target.heading || 0,
          },
          {
            duration,
            easing: 'ease-in-out',
            signal: abortController.signal,
          }
        )
      } else if (target?.position) {
        const { longitude, latitude, z = 1000 } = target.position

        logger.log(`Moving camera to position: ${longitude}, ${latitude}, z: ${z}`)

        await sceneView.goTo(
          {
            position: { longitude, latitude, z },
            tilt: target.tilt || 60,
            heading: target.heading || 0,
          },
          {
            duration,
            easing: 'ease-in-out',
            signal: abortController.signal,
          }
        )
      }
    } catch (error: any) {
      if (error?.name === 'AbortError') {
        logger.log('Camera animation cancelled (new animation started)')
      } else {
        logger.error('Camera move failed:', error)
      }
    } finally {
      if (cameraAbortControllerRef.current === abortController) {
        cameraAbortControllerRef.current = null
      }
    }
  }, [sceneView, cancelOngoingCameraAnimation])

  /** Zoom to extent of features, with abort handling. */
  const zoomToExtent = useCallback(async (
    extent: __esri.Extent,
    totalCount: number,
  ) => {
    if (!sceneView) return

    cancelOngoingCameraAnimation()

    const abortController = new AbortController()
    cameraAbortControllerRef.current = abortController

    try {
      if (totalCount <= 1) {
        await sceneView.goTo(extent.expand(1.1), {
          duration: 2000,
          easing: 'ease-in-out',
          signal: abortController.signal,
        })
        logger.log(`Spotlight zoom to single-point extent`)
      } else {
        const expandFactor = totalCount <= 3 ? 1.3 : 1.5
        await sceneView.goTo(extent.expand(expandFactor), {
          duration: 1500,
          easing: 'ease-in-out',
          signal: abortController.signal,
        })
        logger.log(`Zoomed to layer extent (expand: ${expandFactor}, count: ${totalCount})`)
      }
    } catch (error: any) {
      if (error?.name === 'AbortError') {
        logger.log('Zoom to extent cancelled')
      } else {
        logger.warn('Could not zoom to extent:', error)
      }
    } finally {
      if (cameraAbortControllerRef.current === abortController) {
        cameraAbortControllerRef.current = null
      }
    }
  }, [sceneView, cancelOngoingCameraAnimation])

  /** Zoom to the extent of a specific feature layer (by searching featureLayersRef). */
  const executeZoomToLayerExtent = useCallback(async (
    payload: any,
    featureLayersRef: React.MutableRefObject<Map<string, __esri.FeatureLayer>>,
  ) => {
    if (!sceneView) return

    const { layer_type, expand_factor = 1.2 } = payload

    let targetLayer: __esri.FeatureLayer | undefined
    featureLayersRef.current.forEach((layer, layerId) => {
      if (layerId.includes(layer_type)) {
        targetLayer = layer
      }
    })

    if (!targetLayer) {
      logger.warn(`No FeatureLayer found for type: ${layer_type}`)
      return
    }

    try {
      const query = targetLayer.createQuery()
      const result = await targetLayer.queryExtent(query)

      if (result.extent) {
        cancelOngoingCameraAnimation()

        const abortController = new AbortController()
        cameraAbortControllerRef.current = abortController

        await sceneView.goTo(result.extent.expand(expand_factor), {
          duration: 1500,
          easing: 'ease-in-out',
          signal: abortController.signal,
        })
        logger.log(`Zoomed to extent of ${targetLayer.title}`)

        if (cameraAbortControllerRef.current === abortController) {
          cameraAbortControllerRef.current = null
        }
      } else {
        logger.warn('No extent returned from query')
      }
    } catch (error: any) {
      if (error?.name === 'AbortError') {
        logger.log('Zoom to layer extent cancelled')
      } else {
        logger.error('Failed to zoom to layer extent:', error)
      }
    }
  }, [sceneView, cancelOngoingCameraAnimation])

  return {
    cameraAbortControllerRef,
    cancelOngoingCameraAnimation,
    executeCameraMove,
    zoomToExtent,
    executeZoomToLayerExtent,
  }
}
