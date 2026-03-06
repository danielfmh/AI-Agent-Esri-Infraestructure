/**
 * Renderer building utilities - pure functions for symbol/renderer creation.
 *
 * Extracted from useMapActions.ts to keep each module focused.
 * No React hooks here - these are pure functions usable anywhere.
 */

import SimpleLineSymbol from '@arcgis/core/symbols/SimpleLineSymbol'
import SimpleFillSymbol from '@arcgis/core/symbols/SimpleFillSymbol'
import TextSymbol from '@arcgis/core/symbols/TextSymbol'
import PopupTemplate from '@arcgis/core/PopupTemplate'
import SimpleRenderer from '@arcgis/core/renderers/SimpleRenderer'
import ClassBreaksRenderer from '@arcgis/core/renderers/ClassBreaksRenderer'
import UniqueValueRenderer from '@arcgis/core/renderers/UniqueValueRenderer'
import HeatmapRenderer from '@arcgis/core/renderers/HeatmapRenderer'
import SizeVariable from '@arcgis/core/renderers/visualVariables/SizeVariable'
import ColorVariable from '@arcgis/core/renderers/visualVariables/ColorVariable'
import OpacityVariable from '@arcgis/core/renderers/visualVariables/OpacityVariable'
import PointSymbol3D from '@arcgis/core/symbols/PointSymbol3D'
import IconSymbol3DLayer from '@arcgis/core/symbols/IconSymbol3DLayer'
import LineCallout3D from '@arcgis/core/symbols/callouts/LineCallout3D'
import LabelClass from '@arcgis/core/layers/support/LabelClass'
import LabelSymbol3D from '@arcgis/core/symbols/LabelSymbol3D'
import TextSymbol3DLayer from '@arcgis/core/symbols/TextSymbol3DLayer'

// Default color when not specified by LLM (cyan)
export const DEFAULT_COLOR: [number, number, number, number] = [0, 200, 255, 1]

// Default size for markers when not specified by LLM
export const DEFAULT_MARKER_SIZE = 10

/** Convert color from various formats to ArcGIS-compatible RGBA tuple. */
export function parseColor(color: any): [number, number, number, number] {
  if (Array.isArray(color)) {
    const [r, g, b, a = 1] = color
    return [r, g, b, a]
  }
  if (typeof color === 'string' && color.startsWith('#')) {
    const hex = color.replace('#', '')
    const r = parseInt(hex.substring(0, 2), 16)
    const g = parseInt(hex.substring(2, 4), 16)
    const b = parseInt(hex.substring(4, 6), 16)
    return [r, g, b, 1]
  }
  return [0, 200, 255, 1]
}

/** Create 3D point symbol with floating effect (callout line). */
export function createPointSymbol3D(
  color: [number, number, number, number],
  size: number,
  style?: string
): PointSymbol3D {
  const primitive = style === 'square' ? 'square' :
                    style === 'triangle' ? 'triangle' :
                    style === 'diamond' ? 'kite' : 'circle'

  return new PointSymbol3D({
    symbolLayers: [
      new IconSymbol3DLayer({
        resource: { primitive },
        material: { color },
        outline: { color: [255, 255, 255, 0.9], size: 1.5 },
        size
      })
    ],
    verticalOffset: {
      screenLength: 80,
      maxWorldLength: 200,
      minWorldLength: 20
    },
    callout: new LineCallout3D({
      size: 2,
      color: [255, 255, 255, 0.7],
      border: { color: [0, 0, 0, 0.3] }
    })
  })
}

/** Create symbol based on geometry type. */
export function createSymbolForGeometry(
  geometryType: string,
  color: [number, number, number, number],
  sizeOrWidth: number,
  style?: string
): PointSymbol3D | SimpleLineSymbol | SimpleFillSymbol {
  if (geometryType === 'esriGeometryPolyline') {
    return new SimpleLineSymbol({
      style: 'solid',
      color,
      width: sizeOrWidth || 3,
    })
  } else if (geometryType === 'esriGeometryPolygon') {
    const fillColor: [number, number, number, number] = [color[0], color[1], color[2], color[3] * 0.3]
    return new SimpleFillSymbol({
      style: 'solid',
      color: fillColor,
      outline: {
        style: 'solid',
        color,
        width: sizeOrWidth || 2,
      },
    })
  } else {
    return createPointSymbol3D(color, sizeOrWidth || DEFAULT_MARKER_SIZE, style)
  }
}

/** Build visual variables (size, color, opacity) from renderer config. */
function buildVisualVariables(rendererConfig: any): __esri.VisualVariable[] {
  const visualVariables: __esri.VisualVariable[] = []
  if (!rendererConfig.visual_variables) return visualVariables

  for (const vv of rendererConfig.visual_variables) {
    if (vv.type === 'size' && vv.stops) {
      visualVariables.push(new SizeVariable({
        field: vv.field,
        stops: vv.stops.map((s: any) => ({ value: s.value, size: s.size })),
      }))
    } else if (vv.type === 'color' && vv.stops) {
      visualVariables.push(new ColorVariable({
        field: vv.field,
        stops: vv.stops.map((s: any) => ({ value: s.value, color: parseColor(s.color) })),
      }))
    } else if (vv.type === 'opacity' && vv.stops) {
      visualVariables.push(new OpacityVariable({
        field: vv.field,
        stops: vv.stops.map((s: any) => ({ value: s.value, opacity: s.opacity })),
      }))
    }
  }
  return visualVariables
}

/** Get the default size/width for a geometry type from symbol config. */
function getDefaultSizeOrWidth(geometryType: string, symbolConfig: any): number {
  if (geometryType === 'esriGeometryPolyline') return symbolConfig.width || 3
  if (geometryType === 'esriGeometryPolygon') return symbolConfig.outline_width || 2
  return symbolConfig.size || 8
}

/** Get size/width for a class break or unique value entry. */
function getBreakSizeOrWidth(geometryType: string, entry: any): number {
  if (geometryType === 'esriGeometryPolyline') return entry.width || entry.size || 3
  if (geometryType === 'esriGeometryPolygon') return entry.outline_width || 2
  return entry.size || entry.width || 10
}

/** Build renderer from LLM config (simple, class-breaks, unique-value, heatmap). */
export function buildRenderer(rendererConfig: any, geometryType?: string): __esri.Renderer | undefined {
  const rendererType = rendererConfig.type || 'simple'
  const symbolConfig = rendererConfig.symbol || {}
  const defaultColor = parseColor(symbolConfig.color || DEFAULT_COLOR)
  const effectiveGeometryType = geometryType || 'esriGeometryPoint'
  const visualVariables = buildVisualVariables(rendererConfig)

  if (rendererType === 'heatmap') {
    const colorStops = (rendererConfig.colorStops || [
      { ratio: 0, color: [0, 0, 255, 0] },
      { ratio: 0.2, color: [0, 100, 255, 0.5] },
      { ratio: 0.5, color: [0, 255, 100, 0.7] },
      { ratio: 0.75, color: [255, 255, 0, 0.85] },
      { ratio: 1, color: [255, 0, 0, 1] },
    ]).map((stop: any) => ({
      ratio: stop.ratio,
      color: parseColor(stop.color),
    }))

    return new HeatmapRenderer({
      field: rendererConfig.field || undefined,
      colorStops,
      radius: rendererConfig.radius || 18,
      maxDensity: rendererConfig.maxDensity || 0.01,
      minDensity: rendererConfig.minDensity || 0,
    })
  }

  if (rendererType === 'class-breaks' && rendererConfig.field) {
    const classBreaks = [...(rendererConfig.class_breaks || [])]
      .sort((a: any, b: any) => (a.min ?? 0) - (b.min ?? 0))

    return new ClassBreaksRenderer({
      field: rendererConfig.field,
      defaultSymbol: createSymbolForGeometry(
        effectiveGeometryType, defaultColor,
        getDefaultSizeOrWidth(effectiveGeometryType, symbolConfig),
        symbolConfig.style
      ),
      defaultLabel: 'Otros',
      classBreakInfos: classBreaks.map((cb: any) => ({
        minValue: cb.min,
        maxValue: cb.max,
        symbol: createSymbolForGeometry(
          effectiveGeometryType,
          cb.color ? parseColor(cb.color) : defaultColor,
          getBreakSizeOrWidth(effectiveGeometryType, cb),
          cb.style
        ),
        label: cb.label || `${cb.min} - ${cb.max}`,
      })),
      visualVariables: visualVariables.length > 0 ? visualVariables : undefined,
    })
  }

  if (rendererType === 'unique-value' && rendererConfig.field) {
    const uniqueValues = rendererConfig.unique_values || []
    const defaultSymbolConfig = rendererConfig.default_symbol || {}

    return new UniqueValueRenderer({
      field: rendererConfig.field,
      defaultSymbol: createSymbolForGeometry(
        effectiveGeometryType,
        parseColor(defaultSymbolConfig.color || [100, 100, 100, 1]),
        getDefaultSizeOrWidth(effectiveGeometryType, defaultSymbolConfig),
        defaultSymbolConfig.style
      ),
      defaultLabel: 'Otros',
      uniqueValueInfos: uniqueValues.map((uv: any) => ({
        value: uv.value,
        symbol: createSymbolForGeometry(
          effectiveGeometryType,
          parseColor(uv.color),
          getBreakSizeOrWidth(effectiveGeometryType, uv),
          uv.style
        ),
        label: uv.label || String(uv.value),
      })),
      visualVariables: visualVariables.length > 0 ? visualVariables : undefined,
    })
  }

  // SimpleRenderer: Default renderer with single symbol for all features
  const sizeOrWidth = effectiveGeometryType === 'esriGeometryPolyline'
    ? (symbolConfig.width || 3)
    : effectiveGeometryType === 'esriGeometryPolygon'
      ? (symbolConfig.outline?.width || 2)
      : (symbolConfig.size || DEFAULT_MARKER_SIZE)

  return new SimpleRenderer({
    symbol: createSymbolForGeometry(effectiveGeometryType, defaultColor, sizeOrWidth, symbolConfig.style),
    visualVariables: visualVariables.length > 0 ? visualVariables : undefined,
  })
}

/** Format field label for display (uses aliases if available, else humanizes field name). */
export function formatFieldLabel(field: string, fieldAliases?: Record<string, string>): string {
  if (fieldAliases?.[field]) return fieldAliases[field]
  return field
    .replace(/_/g, ' ')
    .replace(/([A-Z])/g, ' $1')
    .replace(/^./, s => s.toUpperCase())
    .trim()
}

/** Format field value for display (auto-detects type). */
export function formatFieldValue(field: string, value: any): string {
  if (value === null || value === undefined) return '-'

  if (field.toLowerCase().includes('time') || field.toLowerCase().includes('date') || field.toLowerCase().includes('fecha')) {
    if (typeof value === 'number' && value > 1000000000000) {
      return new Date(value).toLocaleString()
    }
  }

  if (typeof value === 'number') {
    if (Number.isInteger(value)) return value.toLocaleString()
    return Number(value).toFixed(2)
  }

  return String(value)
}

/** Build popup content HTML from attributes. */
export function buildPopupContent(
  attributes: Record<string, any>,
  description?: string,
  priorityFields?: string[],
  fieldAliases?: Record<string, string>
): string {
  if (!attributes || Object.keys(attributes).length === 0) {
    return description || ''
  }

  const skipFields = new Set([
    'objectid', 'fid', 'globalid', 'shape', 'geometry',
    'shape_length', 'shape_area'
  ])

  const rows: string[] = []
  const shown = new Set<string>()

  if (priorityFields) {
    for (const field of priorityFields) {
      const value = attributes[field]
      if (value !== undefined && value !== null && value !== '') {
        const label = formatFieldLabel(field, fieldAliases)
        const formattedValue = formatFieldValue(field, value)
        rows.push(`<tr><td style="font-weight:bold;padding:4px 8px 4px 0;">${label}</td><td style="padding:4px 0;">${formattedValue}</td></tr>`)
        shown.add(field)
      }
    }
  }

  for (const [field, value] of Object.entries(attributes)) {
    if (skipFields.has(field.toLowerCase())) continue
    if (shown.has(field)) continue
    if (value === undefined || value === null || value === '') continue

    const label = formatFieldLabel(field, fieldAliases)
    const formattedValue = formatFieldValue(field, value)
    rows.push(`<tr><td style="font-weight:bold;padding:4px 8px 4px 0;">${label}</td><td style="padding:4px 0;">${formattedValue}</td></tr>`)
  }

  if (rows.length === 0) {
    return description || 'No additional information available.'
  }

  return `<table style="font-size:12px;">${rows.slice(0, 10).join('')}</table>`
}

/** Build PopupTemplate from config - shows ALL fields using function content. */
export function buildPopupTemplate(popupConfig: any, display_field?: string): PopupTemplate {
  const titleField = popupConfig?.title_field || display_field || 'OBJECTID'

  return new PopupTemplate({
    title: `{${titleField}}`,
    outFields: ['*'],
    content: (feature: any) => {
      const attributes = feature.graphic.attributes
      if (!attributes) return 'No hay atributos disponibles'

      const rows = Object.entries(attributes)
        .filter(([key]) => !['Shape', 'shape', 'SHAPE'].includes(key))
        .map(([key, value]) => {
          const displayValue = value === null || value === undefined ? '-' : String(value)
          return `<tr><td style="font-weight:500;padding:4px 12px 4px 0;color:rgba(148,163,184,0.9);white-space:nowrap;">${key}</td><td style="padding:4px 0;color:rgba(230,235,240,0.95);">${displayValue}</td></tr>`
        })
        .join('')

      return `<table style="font-size:12px;font-family:Inter,-apple-system,sans-serif;width:100%;">${rows}</table>`
    }
  })
}

/** Build LabelClass for 3D labeling - adapts to geometry type. */
export function buildLabelingInfo(labelField: string, geometryType?: string): LabelClass[] {
  const isPoint = !geometryType || geometryType === 'esriGeometryPoint' || geometryType === 'point'

  const textLayer = new TextSymbol3DLayer({
    material: { color: [230, 235, 240, 0.9] },
    font: {
      size: isPoint ? 9 : 10,
      family: 'Inter, -apple-system, BlinkMacSystemFont, sans-serif',
      weight: 'normal'
    },
    halo: {
      color: [15, 23, 42, 0.6],
      size: 1.2
    }
  })

  const symbolConfig: any = { symbolLayers: [textLayer] }

  if (isPoint) {
    symbolConfig.verticalOffset = {
      screenLength: 40,
      maxWorldLength: 100,
      minWorldLength: 10
    }
    symbolConfig.callout = new LineCallout3D({
      size: 0.75,
      color: [148, 163, 184, 0.4]
    })
  }

  return [new LabelClass({
    labelExpressionInfo: { expression: `$feature.${labelField}` },
    symbol: new LabelSymbol3D(symbolConfig)
  })]
}

// Re-export TextSymbol for marker labels in useLayerActions
export { TextSymbol }
