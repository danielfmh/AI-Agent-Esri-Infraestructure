/**
 * OAuth2 authorization flow: login redirect, code exchange, CSRF validation
 */

import { useState, useEffect, useCallback } from 'react'
import { logger } from '../utils/logger'

const OAUTH_STATE_KEY = 'arcgis_oauth_state'

export interface OAuthConfig {
  portalUrl: string
  clientId: string
  redirectUri: string
}

export interface OAuthResult {
  access_token: string
  refresh_token: string
  expires_in: number
  username: string
}

export function useOAuthFlow() {
  const [oauthConfig, setOauthConfig] = useState<OAuthConfig | null>(null)
  const [authResult, setAuthResult] = useState<OAuthResult | null>(null)
  const [isExchanging, setIsExchanging] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Fetch OAuth config from backend
  useEffect(() => {
    const fetchConfig = async () => {
      try {
        const response = await fetch('/api/auth/arcgis/config')
        const data = await response.json()
        setOauthConfig({
          portalUrl: data.portal_url,
          clientId: data.client_id,
          redirectUri: data.redirect_uri,
        })
      } catch (e) {
        logger.error('Failed to fetch OAuth config:', e)
        setError('Failed to load OAuth configuration')
      }
    }
    fetchConfig()
  }, [])

  // Redirect to ArcGIS OAuth
  const login = useCallback(() => {
    if (!oauthConfig) {
      setError('ArcGIS OAuth not configured')
      return
    }

    const csrfState = crypto.randomUUID()
    sessionStorage.setItem(OAUTH_STATE_KEY, csrfState)

    const authUrl = new URL(`${oauthConfig.portalUrl}/sharing/rest/oauth2/authorize`)
    authUrl.searchParams.set('client_id', oauthConfig.clientId)
    authUrl.searchParams.set('response_type', 'code')
    authUrl.searchParams.set('redirect_uri', oauthConfig.redirectUri)
    authUrl.searchParams.set('state', csrfState)

    window.location.href = authUrl.toString()
  }, [oauthConfig])

  // Exchange authorization code for tokens
  const exchangeCode = useCallback(async (code: string) => {
    setIsExchanging(true)
    setError(null)

    try {
      const response = await fetch('/api/auth/arcgis/callback?' + new URLSearchParams({ code }))
      const data = await response.json()

      if (data.success) {
        setAuthResult({
          access_token: data.access_token,
          refresh_token: data.refresh_token,
          expires_in: data.expires_in || 7200,
          username: data.username,
        })
        window.history.replaceState({}, '', '/')
      } else {
        throw new Error(data.detail || 'Authentication failed')
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Authentication failed')
    } finally {
      setIsExchanging(false)
    }
  }, [])

  // Detect OAuth callback on mount (CSRF validation)
  useEffect(() => {
    const urlParams = new URLSearchParams(window.location.search)
    const code = urlParams.get('code')

    if (code && window.location.pathname.includes('/oauth/callback')) {
      const returnedState = urlParams.get('state')
      const storedState = sessionStorage.getItem(OAUTH_STATE_KEY)
      sessionStorage.removeItem(OAUTH_STATE_KEY)

      if (!storedState || returnedState !== storedState) {
        logger.error('[Auth] OAuth state mismatch — possible CSRF attack')
        setError('OAuth state validation failed. Please try logging in again.')
        window.history.replaceState({}, '', '/')
        return
      }

      exchangeCode(code)
    }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps -- runs once on redirect

  return { oauthConfig, login, authResult, isExchanging, error }
}
