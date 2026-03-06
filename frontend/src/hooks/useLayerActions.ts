/**
 * Layer action hook - handles FeatureLayer CRUD, markers, and symbology.
 *
 * Extracted from useMapActions.ts to keep each module focused.
 */

import { useCallback, useRef } from 'react'
import type SceneView from '@arcgis/core/views/SceneView'
import Graphic from '@arcgis/core/Graphic'
import Point from '@arcgis/core/geometry/Point'
import SimpleMarkerSymbol from '@arcgis/core/symbols/SimpleMarkerSymbol'
import PopupTemplate from '@arcgis/core/PopupTemplate'
import FeatureLayer from '@arcgis/core/layers/FeatureLayer'
import esriConfig from '@arcgis/core/config'

import { logger } from '../utils/logger'
import {
  DEFAULT_COLOR,
  DEFAULT_MARKER_SIZE,
  parseColor,
  buildRenderer,
  buildPopupTemplate,
  buildPopupContent,
  buildLabelingInfo,
  TextSymbol,
} from './rendererUtils'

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

interface UseLayerActionsOptions {
  sceneView: SceneView | null
  syncCallbacks?: SyncCallbacks
  zoomToExtent: (extent: __esri.Extent, totalCount: number) => Promise<void>
}

export function useLayerActions({
  sceneView,
  syncCallbacks,
  zoomToExtent,
}: UseLayerActionsOptions) {
  const markersLayerRef = useRef<__esri.GraphicsLayer | null>(null)
  const featureLayersRef = useRef<Map<string, __esri.FeatureLayer>>(new Map())

  const getMarkersLayer = useCallback(() => {
    if (!sceneView) return null

    if (markersLayerRef.current) {
      return markersLayerRef.current
    }

    const existingLayer = sceneView.map?.findLayerById('agent-markers') as __esri.GraphicsLayer
    if (existingLayer) {
      markersLayerRef.current = existingLayer
      return existingLayer
    }

    return null
  }, [sceneView])

  const executeAddMarker = useCallback((payload: any) => {
    if (!sceneView) return

    const layer = getMarkersLayer()
    if (!layer) return

    const {
      position,
      title,
      description,
      type = 'default',
      id,
      attributes = {},
      color: customColor,
      size: customSize,
    } = payload

    const { longitude, latitude, z = 0 } = position || {}
    if (longitude === undefined || latitude === undefined) return

    const color = parseColor(customColor || DEFAULT_COLOR)
    const size = customSize || DEFAULT_MARKER_SIZE

    const point = new Point({ longitude, latitude, z: z || 100 })

    const markerSymbol = new SimpleMarkerSymbol({
      style: 'circle',
      color,
      size: `${size}px`,
      outline: { color: [255, 255, 255, 0.9], width: 1.5 },
    })

    const popupContent = buildPopupContent(attributes, description)

    const graphic = new Graphic({
      geometry: point,
      symbol: markerSymbol,
      attributes: {
        id: id || `marker-${Date.now()}`,
        title, description, type,
        ...attributes,
      },
      popupTemplate: new PopupTemplate({
        title: title || attributes?.place || attributes?.name || 'Feature',
        content: popupContent,
        outFields: ['*'],
      }),
    })

    layer.add(graphic)
    logger.log(`Added marker: ${title || id} at [${longitude}, ${latitude}]`)

    if (title && size >= 12) {
      const labelSymbol = new TextSymbol({
        text: title.length > 25 ? title.substring(0, 25) + '...' : title,
        color: 'white',
        haloColor: [0, 0, 0, 0.8],
        haloSize: 1.5,
        font: { size: 10, family: 'sans-serif', weight: 'bold' },
        yoffset: size + 8,
      })

      layer.add(new Graphic({
        geometry: point,
        symbol: labelSymbol,
        attributes: { id: `label-${id || Date.now()}`, parentId: id, isLabel: true },
      }))
    }
  }, [sceneView, getMarkersLayer])

  const executeClearMarkers = useCallback((payload?: any) => {
    const layer = getMarkersLayer()
    if (!layer) return

    if (payload?.type) {
      const toRemove = layer.graphics.filter((g) => g.attributes?.type === payload.type)
      layer.removeMany(toRemove.toArray())
    } else {
      layer.removeAll()
    }
  }, [getMarkersLayer])

  const executeSetSymbology = useCallback(async (payload: any) => {
    if (!sceneView) return

    const { layer_type, renderer: rendererConfig, geometry_type: payloadGeomType } = payload
    if (!rendererConfig) {
      logger.log('Set symbology: no renderer config provided')
      return
    }

    let targetLayer: __esri.FeatureLayer | undefined
    featureLayersRef.current.forEach((layer, layerId) => {
      if (!layer_type || layerId.includes(layer_type)) {
        targetLayer = layer
      }
    })

    if (!targetLayer) {
      logger.warn(`No FeatureLayer found for symbology update: ${layer_type}`)
      return
    }

    if (!targetLayer.loaded) {
      try {
        await targetLayer.load()
      } catch (err) {
        logger.warn('Could not load layer for symbology update:', err)
        return
      }
    }

    let esriGeomType = payloadGeomType
    if (!esriGeomType) {
      const geometryType = targetLayer.geometryType || 'point'
      esriGeomType = geometryType === 'point' ? 'esriGeometryPoint'
        : geometryType === 'polyline' ? 'esriGeometryPolyline'
        : geometryType === 'polygon' ? 'esriGeometryPolygon'
        : 'esriGeometryPoint'
    }

    const newRenderer = buildRenderer(rendererConfig, esriGeomType)
    if (newRenderer) {
      targetLayer.renderer = newRenderer
      logger.log(`Updated renderer on ${targetLayer.title} to ${rendererConfig.type} (geometry: ${esriGeomType})`)
    }
  }, [sceneView])

  const executeAddFeatureLayer = useCallback(async (payload: any) => {
    if (!sceneView) return

    const {
      service_url,
      definition_expression,
      layer_type,
      display_field,
      renderer: rendererConfig,
      popup_template: popupConfig,
      total_count,
      geometry_type,
      min_scale,
      max_scale,
      opacity: layerOpacity,
      visible = true,
      refresh_interval,
      elevation_info,
      labels_visible,
      label_field,
      zoom_to_extent = false,
    } = payload

    const effectiveLabelField = label_field || display_field || 'OBJECTID'

    if (!service_url) {
      logger.error('No service URL provided for FeatureLayer')
      return
    }

    let cleanUrl = service_url.trim()
    if (cleanUrl.endsWith('/')) {
      cleanUrl = cleanUrl.slice(0, -1)
    }

    logger.log('='.repeat(60))
    logger.log('CREATING FEATURE LAYER')
    logger.log(`Service URL: ${cleanUrl}`)
    logger.log(`Definition Expression: ${definition_expression}`)
    logger.log(`Expected features: ${total_count}`)
    logger.log(`Layer type: ${layer_type}`)

    const interceptors = esriConfig.request.interceptors ?? []
    logger.log(`Registered interceptors count: ${interceptors.length}`)
    interceptors.forEach((i: any, idx: number) => {
      logger.log(`  Interceptor ${idx}: urls=${i.urls}, has before=${!!i.before}`)
    })
    logger.log('='.repeat(60))

    try {
      let renderer: __esri.Renderer | undefined
      if (rendererConfig) {
        renderer = buildRenderer(rendererConfig, geometry_type)
        logger.log(`Built renderer for geometry type: ${geometry_type || 'esriGeometryPoint (default)'}`)
      }

      const popupTemplate = buildPopupTemplate(popupConfig, display_field)

      const layerTitle = layer_type
        ? layer_type.charAt(0).toUpperCase() + layer_type.slice(1).replace(/_/g, ' ')
        : 'Data Layer'

      const layerConfig: __esri.FeatureLayerProperties = {
        url: cleanUrl,
        title: layerTitle,
        definitionExpression: definition_expression || '1=1',
        outFields: ['*'],
        renderer,
        popupTemplate,
        legendEnabled: true,
        popupEnabled: true,
        visible,
      }

      if (min_scale !== undefined) layerConfig.minScale = min_scale
      if (max_scale !== undefined) layerConfig.maxScale = max_scale
      if (layerOpacity !== undefined) layerConfig.opacity = layerOpacity
      if (refresh_interval && refresh_interval > 0) layerConfig.refreshInterval = refresh_interval

      layerConfig.labelsVisible = labels_visible ?? true
      layerConfig.labelingInfo = buildLabelingInfo(effectiveLabelField, geometry_type)

      if (elevation_info) {
        layerConfig.elevationInfo = elevation_info
      }

      const featureLayer = new FeatureLayer(layerConfig)

      const layerId = `feature-layer-${layer_type || 'data'}-${Date.now()}`
      featureLayer.id = layerId

      sceneView.map?.add(featureLayer)
      logger.log(`FeatureLayer added to map: ${layerId}`)
      featureLayersRef.current.set(layerId, featureLayer)

      await featureLayer.load()
      logger.log(`FeatureLayer loaded successfully: ${featureLayer.title}`)
      logger.log(`  - Geometry type: ${featureLayer.geometryType}`)
      logger.log(`  - Definition expression: ${featureLayer.definitionExpression}`)

      if (syncCallbacks?.syncLayerAdded) {
        syncCallbacks.syncLayerAdded(layerId, layerTitle, service_url, definition_expression, rendererConfig?.type)
      }

      // Zoom to extent if requested
      if (zoom_to_extent && featureLayer.capabilities?.query?.supportsExtent) {
        try {
          const query = featureLayer.createQuery()
          const result = await featureLayer.queryExtent(query)
          if (result.extent) {
            await zoomToExtent(result.extent, total_count ?? 0)
          }
        } catch (extentError: any) {
          if (extentError?.name !== 'AbortError') {
            logger.warn('Could not zoom to extent:', extentError)
          }
        }
      }

      return featureLayer

    } catch (error: any) {
      logger.error('Failed to create FeatureLayer:', error)
      if (error instanceof Error) {
        logger.error('Error name:', error.name)
        logger.error('Error message:', error.message)
      }
      if (error?.details) {
        logger.error('Error details:', JSON.stringify(error.details, null, 2))
      }
      logger.error('Attempted URL:', cleanUrl)
    }
  }, [sceneView, syncCallbacks, zoomToExtent])

  const executeClearFeatureLayers = useCallback((payload?: any) => {
    if (!sceneView) return

    const layerType = payload?.layer_type

    if (payload?.immediate) {
      let removedCount = 0
      const removedIds: string[] = []

      featureLayersRef.current.forEach((layer, layerId) => {
        if (!layerType || layerId.includes(layerType)) {
          sceneView.map?.remove(layer)
          layer.destroy()
          featureLayersRef.current.delete(layerId)
          removedCount++
          removedIds.push(layerId)
          logger.log(`Removed and destroyed FeatureLayer: ${layerId}`)
        }
      })

      if (removedCount > 0) {
        logger.log(`Cleared ${removedCount} FeatureLayer(s)`)

        if (syncCallbacks?.syncLayersCleared) {
          syncCallbacks.syncLayersCleared()
        } else if (syncCallbacks?.syncLayerRemoved) {
          removedIds.forEach(id => syncCallbacks.syncLayerRemoved?.(id))
        }
      }
    } else {
      logger.log('Clear feature layers queued (will be handled by add_feature_layer)')
    }
  }, [sceneView, syncCallbacks])

  return {
    featureLayersRef,
    executeAddMarker,
    executeClearMarkers,
    executeSetSymbology,
    executeAddFeatureLayer,
    executeClearFeatureLayers,
  }
}
