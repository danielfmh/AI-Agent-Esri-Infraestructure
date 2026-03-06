/**
 * MapSelector Component
 *
 * Displays a grid of WebMaps for the user to select as the active context.
 * After authentication, users must select a map before they can chat.
 */

import { useState } from 'react'
import './MapSelector.css'

export interface WebMapInfo {
  id: string
  title: string
  thumbnail: string | null
  owner?: string
  created?: number
  modified?: number
}

interface MapSelectorProps {
  maps: WebMapInfo[]
  isLoading?: boolean
  onSelect: (mapId: string, mapTitle: string) => void
  onCancel?: () => void
  selectedMapId?: string | null
}

export function MapSelector({
  maps,
  isLoading = false,
  onSelect,
  onCancel,
  selectedMapId,
}: MapSelectorProps) {
  const [hoveredMapId, setHoveredMapId] = useState<string | null>(null)

  if (isLoading) {
    return (
      <div className="map-selector">
        <div className="map-selector-header">
          <h2>Cargando mapas...</h2>
        </div>
        <div className="map-selector-loading">
          <div className="loading-spinner"></div>
          <p>Obteniendo tus WebMaps desde el portal</p>
        </div>
      </div>
    )
  }

  if (maps.length === 0) {
    return (
      <div className="map-selector">
        <div className="map-selector-header">
          <h2>No se encontraron mapas</h2>
        </div>
        <div className="map-selector-empty">
          <p>No tienes WebMaps en tu portal.</p>
          <p>Crea un WebMap en ArcGIS Online o Enterprise para comenzar.</p>
          {onCancel && (
            <button className="map-selector-cancel" onClick={onCancel}>
              Volver
            </button>
          )}
        </div>
      </div>
    )
  }

  return (
    <div className="map-selector">
      <div className="map-selector-header">
        <h2>Selecciona un mapa</h2>
        <p>Elige el WebMap que define el contexto de tu conversación</p>
      </div>

      <div className="map-grid">
        {maps.map((map) => (
          <div
            key={map.id}
            role="button"
            tabIndex={0}
            aria-pressed={selectedMapId === map.id}
            className={`map-card ${selectedMapId === map.id ? 'selected' : ''} ${
              hoveredMapId === map.id ? 'hovered' : ''
            }`}
            onClick={() => {
              if (selectedMapId !== map.id) {
                onSelect(map.id, map.title)
              }
            }}
            onKeyDown={(e) => {
              if ((e.key === 'Enter' || e.key === ' ') && selectedMapId !== map.id) {
                e.preventDefault()
                onSelect(map.id, map.title)
              }
            }}
            onMouseEnter={() => setHoveredMapId(map.id)}
            onMouseLeave={() => setHoveredMapId(null)}
          >
            <div
              className="map-thumbnail"
              style={{
                backgroundImage: map.thumbnail ? `url(${map.thumbnail})` : 'none'
              }}
            >
              {!map.thumbnail && (
                <div className="map-thumbnail-placeholder">
                  <span>Map</span>
                </div>
              )}
              {selectedMapId === map.id && (
                <div className="map-selected-badge">Seleccionado</div>
              )}
            </div>

            <div className="map-info">
              <h3 className="map-title">{map.title}</h3>
              {map.owner && <span className="map-owner">Por: {map.owner}</span>}
              {map.modified && (
                <span className="map-date">
                  Modificado: {formatDate(map.modified)}
                </span>
              )}
            </div>
          </div>
        ))}
      </div>

      {onCancel && (
        <div className="map-selector-footer">
          <button className="map-selector-cancel" onClick={onCancel}>
            Cancelar
          </button>
        </div>
      )}
    </div>
  )
}

function formatDate(timestamp: number): string {
  const date = new Date(timestamp)
  return date.toLocaleDateString('es-ES', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  })
}

export default MapSelector
