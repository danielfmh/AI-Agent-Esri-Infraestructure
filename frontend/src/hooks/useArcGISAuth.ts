/**
 * Hook for ArcGIS OAuth authentication
 *
 * Composition of useOAuthFlow + useArcGISSession + map operations.
 * Public API is unchanged — no consumer changes needed.
 */

import { useState, useEffect, useCallback, useRef } from 'react'
import { useOAuthFlow } from './useOAuthFlow'
import { useArcGISSession } from './useArcGISSession'

export interface WebMapInfo {
  id: string
  title: string
  thumbnail: string | null
  owner?: string
  created?: number
  modified?: number
}

export interface WebMapLayer {
  id: string
  title: string
  url: string
  layer_type: string
  popup_info?: any
  visible: boolean
}

export interface SelectedMap {
  id: string
  title: string
  layers: WebMapLayer[]
}

const SELECTED_MAP_KEY = 'arcgis_selected_map'

interface UseArcGISAuthOptions {
  autoRefresh?: boolean
}

export function useArcGISAuth(options: UseArcGISAuthOptions = {}) {
  const { autoRefresh = true } = options

  // OAuth flow (login, code exchange, CSRF)
  const oauth = useOAuthFlow()

  // Session management (tokens, interceptors, refresh)
  const session = useArcGISSession({
    autoRefresh,
    oauthConfig: oauth.oauthConfig,
  })

  // Map selection state
  const [availableMaps, setAvailableMaps] = useState<WebMapInfo[]>([])
  const [selectedMap, setSelectedMap] = useState<SelectedMap | null>(null)
  const [isLoadingMaps, setIsLoadingMaps] = useState(false)
  const [mapError, setMapError] = useState<string | null>(null)

  // Guard: only restore map once
  const restoredMapAppliedRef = useRef(false)

  // Bridge OAuth result → session authentication
  useEffect(() => {
    if (oauth.authResult) {
      session.setAuthenticated(oauth.authResult)
    }
  }, [oauth.authResult, session.setAuthenticated])

  // Restore selected map from session (once)
  useEffect(() => {
    if (session.restoredMap && !restoredMapAppliedRef.current) {
      restoredMapAppliedRef.current = true
      setSelectedMap(session.restoredMap as SelectedMap)
    }
  }, [session.restoredMap])

  // Fetch user's WebMaps
  const fetchMaps = useCallback(async () => {
    if (!session.isAuthenticated || !session.signedSessionId) return

    setIsLoadingMaps(true)
    setMapError(null)

    try {
      const response = await fetch('/api/auth/arcgis/maps', {
        headers: { 'X-Session-ID': session.signedSessionId },
      })

      const data = await response.json()

      if (data.success) {
        setAvailableMaps(data.maps)
      } else {
        throw new Error(data.detail || 'Failed to fetch maps')
      }
    } catch (e) {
      setMapError(e instanceof Error ? e.message : 'Failed to fetch maps')
      setAvailableMaps([])
    } finally {
      setIsLoadingMaps(false)
    }
  }, [session.isAuthenticated, session.signedSessionId])

  // Select a map as active context
  const selectMap = useCallback(async (mapId: string, mapTitle: string) => {
    if (!session.isAuthenticated || !session.signedSessionId) return

    setIsLoadingMaps(true)
    setMapError(null)

    try {
      const response = await fetch(
        `/api/auth/arcgis/maps/${mapId}/select?title=${encodeURIComponent(mapTitle)}`,
        {
          method: 'POST',
          headers: { 'X-Session-ID': session.signedSessionId },
        }
      )

      const data = await response.json()

      if (data.success) {
        const newSelectedMap: SelectedMap = {
          id: data.map_id,
          title: data.title,
          layers: data.layers,
        }
        setSelectedMap(newSelectedMap)
        localStorage.setItem(SELECTED_MAP_KEY, JSON.stringify(newSelectedMap))
      } else {
        throw new Error(data.detail || 'Failed to select map')
      }
    } catch (e) {
      setMapError(e instanceof Error ? e.message : 'Failed to select map')
    } finally {
      setIsLoadingMaps(false)
    }
  }, [session.isAuthenticated, session.signedSessionId])

  // Clear selected map (go back to map selector)
  const clearSelectedMap = useCallback(() => {
    setSelectedMap(null)
    localStorage.removeItem(SELECTED_MAP_KEY)
  }, [])

  // Logout with map cleanup
  const handleLogout = useCallback(() => {
    session.logout()
    setSelectedMap(null)
    setAvailableMaps([])
  }, [session.logout])

  // Auto-fetch maps when authenticated
  useEffect(() => {
    if (session.isAuthenticated && !selectedMap && availableMaps.length === 0) {
      fetchMaps()
    }
  }, [session.isAuthenticated, selectedMap, availableMaps.length, fetchMaps])

  return {
    // Auth state
    isAuthenticated: session.isAuthenticated,
    isLoading: session.isLoading || oauth.isExchanging,
    accessToken: session.accessToken,
    username: session.username,
    expiresAt: session.expiresAt,
    error: session.error || oauth.error,

    // Auth actions
    login: oauth.login,
    logout: handleLogout,
    refreshToken: session.triggerRefresh,

    // Session
    sessionId: session.sessionId,
    signedSessionId: session.signedSessionId,

    // Map selection
    availableMaps,
    selectedMap,
    isLoadingMaps,
    mapError,
    fetchMaps,
    selectMap,
    clearSelectedMap,

    // Derived state
    isReady: session.isAuthenticated && selectedMap !== null,
    mapLayers: selectedMap?.layers || [],
  }
}
