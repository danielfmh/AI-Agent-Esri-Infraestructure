/**
 * ArcGIS session management: token storage, backend sessions, interceptors, refresh
 */

import { useState, useEffect, useCallback, useRef } from 'react'
import IdentityManager from '@arcgis/core/identity/IdentityManager'
import esriConfig from '@arcgis/core/config'
import { logger } from '../utils/logger'
import type { OAuthConfig, OAuthResult } from './useOAuthFlow'

interface ArcGISAuthState {
  isAuthenticated: boolean
  isLoading: boolean
  accessToken: string | null
  refreshToken: string | null
  username: string | null
  expiresAt: number | null
  error: string | null
}

const TOKEN_STORAGE_KEY = 'arcgis_auth'
const SESSION_STORAGE_KEY = 'arcgis_session'
const SELECTED_MAP_KEY = 'arcgis_selected_map'
const SIGNED_SESSION_KEY = 'arcgis_signed_session'
const MAP_RESTORED_KEY = 'arcgis_map_restored'

export interface RestoredMap {
  id: string
  title: string
  layers?: any[]
}

interface UseArcGISSessionOptions {
  autoRefresh?: boolean
  oauthConfig: OAuthConfig | null
}

export function useArcGISSession(options: UseArcGISSessionOptions) {
  const { autoRefresh = true, oauthConfig } = options

  const [state, setState] = useState<ArcGISAuthState>({
    isAuthenticated: false,
    isLoading: true,
    accessToken: null,
    refreshToken: null,
    username: null,
    expiresAt: null,
    error: null,
  })

  const [signedSessionId, setSignedSessionId] = useState<string | null>(
    () => localStorage.getItem(SIGNED_SESSION_KEY)
  )

  // Map data restored from localStorage during loadStoredAuth
  const [restoredMap, setRestoredMap] = useState<RestoredMap | null>(null)

  // Session ID: base in localStorage (shared across tabs) + tab suffix in sessionStorage
  const [sessionId] = useState<string>(() => {
    let baseId = localStorage.getItem(SESSION_STORAGE_KEY)
    if (!baseId) {
      baseId = `session-${Date.now()}-${Math.random().toString(36).substr(2, 9)}`
      localStorage.setItem(SESSION_STORAGE_KEY, baseId)
    } else {
      const tabIdx = baseId.indexOf('.tab-')
      if (tabIdx !== -1) {
        baseId = baseId.substring(0, tabIdx)
        localStorage.setItem(SESSION_STORAGE_KEY, baseId)
      }
    }

    const TAB_SUFFIX_KEY = 'arcgis_tab_suffix'
    let tabSuffix = sessionStorage.getItem(TAB_SUFFIX_KEY)
    if (!tabSuffix) {
      tabSuffix = Math.random().toString(36).substr(2, 6)
      sessionStorage.setItem(TAB_SUFFIX_KEY, tabSuffix)
    }

    return `${baseId}.tab-${tabSuffix}`
  })

  const isMapAlreadyRestored = () => sessionStorage.getItem(MAP_RESTORED_KEY) === 'true'
  const markMapAsRestored = () => sessionStorage.setItem(MAP_RESTORED_KEY, 'true')

  // Create backend session — returns signed session ID
  const createBackendSession = useCallback(async (
    accessToken: string,
    refreshToken: string,
    expiresIn: number,
    username: string
  ): Promise<string | null> => {
    try {
      const response = await fetch('/api/auth/arcgis/session', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Session-ID': sessionId,
        },
        body: JSON.stringify({
          access_token: accessToken,
          refresh_token: refreshToken,
          expires_in: expiresIn,
          username,
        }),
      })

      const data = await response.json()
      if (data.success && data.session_id) {
        localStorage.setItem(SIGNED_SESSION_KEY, data.session_id)
        setSignedSessionId(data.session_id)
        return data.session_id
      } else {
        logger.warn('Failed to create backend session:', data)
        return null
      }
    } catch (e) {
      logger.error('Failed to create backend session:', e)
      return null
    }
  }, [sessionId])

  // Set auth after OAuth exchange
  const setAuthenticated = useCallback(async (result: OAuthResult) => {
    const expiresAt = Date.now() + result.expires_in * 1000
    const authData = {
      accessToken: result.access_token,
      refreshToken: result.refresh_token,
      username: result.username,
      expiresAt,
    }

    localStorage.setItem(TOKEN_STORAGE_KEY, JSON.stringify(authData))
    await createBackendSession(
      result.access_token, result.refresh_token, result.expires_in, result.username
    )

    setState({
      isAuthenticated: true,
      isLoading: false,
      ...authData,
      error: null,
    })
  }, [createBackendSession])

  // Refresh token
  const refreshTokenAsync = useCallback(async (refreshTkn: string) => {
    try {
      const response = await fetch('/api/auth/arcgis/refresh', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: refreshTkn }),
      })

      const data = await response.json()

      if (data.success) {
        const expiresAt = Date.now() + (data.expires_in || 7200) * 1000
        const newRefreshToken = data.refresh_token || refreshTkn

        const authData = {
          accessToken: data.access_token,
          refreshToken: newRefreshToken,
          username: state.username,
          expiresAt,
        }

        localStorage.setItem(TOKEN_STORAGE_KEY, JSON.stringify(authData))

        setState((prev) => ({
          ...prev,
          isAuthenticated: true,
          isLoading: false,
          accessToken: data.access_token,
          refreshToken: newRefreshToken,
          expiresAt,
          error: null,
        }))
      } else {
        throw new Error('Token refresh failed')
      }
    } catch {
      localStorage.removeItem(TOKEN_STORAGE_KEY)
      setState({
        isAuthenticated: false,
        isLoading: false,
        accessToken: null,
        refreshToken: null,
        username: null,
        expiresAt: null,
        error: 'Session expired',
      })
    }
  }, [state.username])

  // Logout
  const logout = useCallback(() => {
    const currentSigned = signedSessionId
    localStorage.removeItem(TOKEN_STORAGE_KEY)
    localStorage.removeItem(SELECTED_MAP_KEY)
    localStorage.removeItem(SIGNED_SESSION_KEY)
    sessionStorage.removeItem(MAP_RESTORED_KEY)
    setState({
      isAuthenticated: false,
      isLoading: false,
      accessToken: null,
      refreshToken: null,
      username: null,
      expiresAt: null,
      error: null,
    })
    setSignedSessionId(null)

    if (currentSigned) {
      fetch('/api/auth/arcgis/session', {
        method: 'DELETE',
        headers: { 'X-Session-ID': currentSigned },
      }).catch(() => {})
    }
  }, [signedSessionId])

  // Load stored auth on mount and recreate backend session
  useEffect(() => {
    const loadStoredAuth = async () => {
      const stored = localStorage.getItem(TOKEN_STORAGE_KEY)
      if (!stored) {
        setState((prev) => ({ ...prev, isLoading: false }))
        return
      }

      try {
        const data = JSON.parse(stored)
        const now = Date.now()

        if (data.expiresAt && data.expiresAt > now) {
          const expiresIn = Math.floor((data.expiresAt - now) / 1000)
          const signed = await createBackendSession(
            data.accessToken, data.refreshToken, expiresIn, data.username
          )

          setState({
            isAuthenticated: true,
            isLoading: false,
            accessToken: data.accessToken,
            refreshToken: data.refreshToken,
            username: data.username,
            expiresAt: data.expiresAt,
            error: null,
          })

          // Restore selected map
          const storedMap = localStorage.getItem(SELECTED_MAP_KEY)
          if (storedMap && !isMapAlreadyRestored() && signed) {
            try {
              const parsedMap = JSON.parse(storedMap)
              markMapAsRestored()
              setRestoredMap(parsedMap)

              // Re-select on backend to rebuild layer registry
              await fetch(
                `/api/auth/arcgis/maps/${parsedMap.id}/select?title=${encodeURIComponent(parsedMap.title)}`,
                {
                  method: 'POST',
                  headers: { 'X-Session-ID': signed },
                }
              )
            } catch (e) {
              logger.warn('Failed to restore selected map:', e)
              localStorage.removeItem(SELECTED_MAP_KEY)
              sessionStorage.removeItem(MAP_RESTORED_KEY)
            }
          }
        } else if (data.refreshToken && autoRefresh) {
          try {
            const response = await fetch('/api/auth/arcgis/refresh', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ refresh_token: data.refreshToken }),
            })
            const refreshData = await response.json()

            if (refreshData.success) {
              const newExpiresAt = Date.now() + (refreshData.expires_in || 7200) * 1000
              const authData = {
                accessToken: refreshData.access_token,
                refreshToken: data.refreshToken,
                username: data.username,
                expiresAt: newExpiresAt,
              }
              localStorage.setItem(TOKEN_STORAGE_KEY, JSON.stringify(authData))

              await createBackendSession(
                refreshData.access_token, data.refreshToken,
                refreshData.expires_in || 7200, data.username
              )

              setState({
                isAuthenticated: true,
                isLoading: false,
                ...authData,
                error: null,
              })
            } else {
              throw new Error('Refresh failed')
            }
          } catch {
            localStorage.removeItem(TOKEN_STORAGE_KEY)
            localStorage.removeItem(SELECTED_MAP_KEY)
            setState((prev) => ({ ...prev, isLoading: false }))
          }
        } else {
          localStorage.removeItem(TOKEN_STORAGE_KEY)
          localStorage.removeItem(SELECTED_MAP_KEY)
          setState((prev) => ({ ...prev, isLoading: false }))
        }
      } catch {
        localStorage.removeItem(TOKEN_STORAGE_KEY)
        localStorage.removeItem(SELECTED_MAP_KEY)
        setState((prev) => ({ ...prev, isLoading: false }))
      }
    }

    loadStoredAuth()
  }, [autoRefresh, sessionId, createBackendSession])

  // Persist session ID
  useEffect(() => {
    localStorage.setItem(SESSION_STORAGE_KEY, sessionId)
  }, [sessionId])

  // Auto-refresh timer
  useEffect(() => {
    if (!autoRefresh || !state.expiresAt || !state.refreshToken) return

    const now = Date.now()
    const expiresIn = state.expiresAt - now
    const refreshAt = expiresIn - 5 * 60 * 1000

    if (refreshAt <= 0) {
      refreshTokenAsync(state.refreshToken)
      return
    }

    const timeout = setTimeout(() => {
      if (state.refreshToken) {
        refreshTokenAsync(state.refreshToken)
      }
    }, refreshAt)

    return () => clearTimeout(timeout)
  }, [autoRefresh, state.expiresAt, state.refreshToken]) // eslint-disable-line react-hooks/exhaustive-deps

  // ArcGIS request interceptor
  const interceptorRef = useRef<__esri.RequestInterceptor | null>(null)

  useEffect(() => {
    if (state.accessToken && oauthConfig?.portalUrl) {
      const portalUrl = oauthConfig.portalUrl

      let baseHost = ''
      try {
        baseHost = new URL(portalUrl).host
      } catch (e) {
        logger.warn('Could not parse portal URL:', e)
        return
      }

      // Remove existing interceptor
      if (interceptorRef.current && esriConfig.request.interceptors) {
        const index = esriConfig.request.interceptors.indexOf(interceptorRef.current)
        if (index > -1) {
          esriConfig.request.interceptors.splice(index, 1)
        }
      }

      logger.log(`[Auth] Creating interceptor for host: ${baseHost}`)

      const tokenToUse = state.accessToken
      const hostToMatch = baseHost.toLowerCase()

      const interceptor: __esri.RequestInterceptor = {
        before: function(params: any) {
          try {
            const requestUrl = new URL(params.url)
            if (requestUrl.host.toLowerCase() === hostToMatch) {
              logger.log(`[Interceptor] MATCH: ${params.url.substring(0, 80)}...`)
              if (!params.requestOptions) params.requestOptions = {}
              if (!params.requestOptions.query) params.requestOptions.query = {}
              params.requestOptions.query.token = tokenToUse
              logger.log(`[Interceptor] Token added. Query:`, Object.keys(params.requestOptions.query))
            }
          } catch {
            // Invalid URL, skip
          }
        },
      }

      if (esriConfig.request.interceptors) {
        esriConfig.request.interceptors.push(interceptor)
      }
      interceptorRef.current = interceptor

      logger.log(`Registered ArcGIS request interceptor for: ${baseHost}`)

      // Also register with IdentityManager as fallback
      IdentityManager.registerToken({
        server: portalUrl,
        token: state.accessToken,
      })

      const serverUrl = portalUrl.replace('/portal', '/server')
      if (serverUrl !== portalUrl) {
        IdentityManager.registerToken({
          server: serverUrl,
          token: state.accessToken,
        })
      }
    }

    return () => {
      if (interceptorRef.current && esriConfig.request.interceptors) {
        const index = esriConfig.request.interceptors.indexOf(interceptorRef.current)
        if (index > -1) {
          esriConfig.request.interceptors.splice(index, 1)
          logger.log('Removed ArcGIS request interceptor')
        }
        interceptorRef.current = null
      }
    }
  }, [state.accessToken, oauthConfig?.portalUrl])

  // Wrapped refresh for external use
  const triggerRefresh = useCallback(() => {
    if (state.refreshToken) refreshTokenAsync(state.refreshToken)
  }, [state.refreshToken, refreshTokenAsync])

  return {
    ...state,
    sessionId,
    signedSessionId,
    restoredMap,
    setAuthenticated,
    logout,
    triggerRefresh,
  }
}
