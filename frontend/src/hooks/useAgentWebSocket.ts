/**
 * WebSocket hook for agent communication with exponential backoff reconnection
 */

import { useState, useEffect, useCallback, useRef } from 'react'
import type { AgentResponse, AgentAction, VisualizationConfig, ClarificationPayload } from '../types/agent'
import { useAgentStore } from '../stores/agentStore'
import { logger } from '../utils/logger'

// Reconnection configuration
const RECONNECT_CONFIG = {
  baseDelay: 1000,      // Start with 1 second
  maxDelay: 30000,      // Max 30 seconds between retries
  maxRetries: 10,       // Max retry attempts before giving up
  jitterFactor: 0.3,    // 30% jitter to prevent thundering herd
  heartbeatInterval: 30000,  // 30 seconds heartbeat
  heartbeatTimeout: 120000,  // 120 seconds to wait for pong (LLM calls can be slow)
}

interface ReconnectState {
  attempt: number
  isReconnecting: boolean
  nextRetryAt: Date | null
}

interface UseAgentWebSocketOptions {
  url?: string
  sessionId?: string  // Use the same sessionId as auth
  autoConnect?: boolean
  autoReconnect?: boolean  // Enable exponential backoff reconnection
  onNarration?: (text: string) => void
  onAction?: (action: AgentAction) => void
  onVisualization?: (config: VisualizationConfig) => void
  onData?: (data: unknown) => void
  onError?: (error: string) => void
  onComplete?: () => void
  onReconnecting?: (state: ReconnectState) => void  // Callback for retry status
  onReconnectFailed?: () => void  // Called when max retries exceeded
}

/**
 * Calculate exponential backoff delay with jitter
 */
function calculateBackoffDelay(attempt: number): number {
  const { baseDelay, maxDelay, jitterFactor } = RECONNECT_CONFIG

  // Exponential backoff: baseDelay * 2^attempt
  const exponentialDelay = baseDelay * Math.pow(2, attempt)

  // Add jitter to prevent thundering herd
  const jitter = exponentialDelay * jitterFactor * Math.random()

  // Cap at maxDelay
  return Math.min(exponentialDelay + jitter, maxDelay)
}

export function useAgentWebSocket(options: UseAgentWebSocketOptions = {}) {
  const {
    url = `${import.meta.env.VITE_WS_URL || 'ws://localhost:8000'}/api/agent/stream`,
    sessionId: externalSessionId,
    autoConnect = false,
    autoReconnect = true,  // Enable auto-reconnect by default
    onNarration,
    onAction,
    onVisualization,
    onData,
    onError,
    onComplete,
    onReconnecting,
    onReconnectFailed
  } = options

  const [isConnected, setIsConnected] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [reconnectState, setReconnectState] = useState<ReconnectState>({
    attempt: 0,
    isReconnecting: false,
    nextRetryAt: null
  })

  const wsRef = useRef<WebSocket | null>(null)
  const reconnectTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const heartbeatIntervalRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const heartbeatTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const sessionIdRef = useRef<string>(externalSessionId || `session-${Date.now()}`)
  const isConnectingRef = useRef(false)
  const isMountedRef = useRef(true)
  const pendingMessageRef = useRef<{ message: string; arcgisToken?: string } | null>(null)
  const reconnectAttemptRef = useRef(0)
  const intentionalDisconnectRef = useRef(false)  // Track intentional disconnects

  const { setConnected, setSessionId, addAction, setVisualization, setSpotlightData, setPendingClarification, setError: setStoreError, setProcessing, setProcessingStep, addUserMessage, addAssistantMessage } = useAgentStore()

  // Clear all timers
  const clearTimers = useCallback(() => {
    if (reconnectTimeoutRef.current) {
      clearTimeout(reconnectTimeoutRef.current)
      reconnectTimeoutRef.current = null
    }
    if (heartbeatIntervalRef.current) {
      clearInterval(heartbeatIntervalRef.current)
      heartbeatIntervalRef.current = null
    }
    if (heartbeatTimeoutRef.current) {
      clearTimeout(heartbeatTimeoutRef.current)
      heartbeatTimeoutRef.current = null
    }
  }, [])

  // Start heartbeat monitoring
  const startHeartbeat = useCallback(() => {
    if (heartbeatIntervalRef.current) {
      clearInterval(heartbeatIntervalRef.current)
    }

    heartbeatIntervalRef.current = setInterval(() => {
      if (wsRef.current?.readyState === WebSocket.OPEN) {
        // Send ping
        try {
          wsRef.current.send(JSON.stringify({ type: 'ping' }))

          // Set timeout for pong response
          heartbeatTimeoutRef.current = setTimeout(() => {
            logger.warn('Heartbeat timeout - connection may be stale')
            // Force reconnection on heartbeat timeout
            if (wsRef.current) {
              wsRef.current.close()
            }
          }, RECONNECT_CONFIG.heartbeatTimeout)
        } catch (e) {
          logger.error('Failed to send heartbeat:', e)
        }
      }
    }, RECONNECT_CONFIG.heartbeatInterval)
  }, [])

  // Handle incoming messages
  const handleMessage = useCallback((event: MessageEvent) => {
    try {
      const response: AgentResponse = JSON.parse(event.data)

      // Clear heartbeat timeout on any message (server is alive)
      if (heartbeatTimeoutRef.current) {
        clearTimeout(heartbeatTimeoutRef.current)
        heartbeatTimeoutRef.current = null
      }

      switch (response.type) {
        case 'connected':
          // Keep the signed session_id in sessionIdRef for reconnections.
          // Only update the store with the server-verified (plain) session_id.
          logger.log('Connected with session:', response.payload.session_id)
          setSessionId(response.payload.session_id as string)
          break

        case 'pong':
          // Heartbeat response received - connection is healthy
          break

        case 'narration':
          const narrationText = response.payload.text as string
          // Only add to history if it's a meaningful response (not processing status)
          if (narrationText && !narrationText.includes('Procesando') && !narrationText.includes('completada')) {
            addAssistantMessage(narrationText)
          }
          onNarration?.(narrationText)
          break

        case 'action':
          const action = response.payload as unknown as AgentAction
          addAction(action)
          onAction?.(action)
          break

        case 'visualization':
          const vizConfig = response.payload as unknown as VisualizationConfig
          setVisualization(vizConfig)
          // Handle spotlight mode
          if (vizConfig.is_spotlight && vizConfig.spotlight_data) {
            setSpotlightData(vizConfig.spotlight_data)
          } else {
            setSpotlightData(null)
          }
          onVisualization?.(vizConfig)
          break

        case 'data':
          onData?.(response.payload)
          break

        case 'error':
          const errorMsg = response.payload.message as string
          setError(errorMsg)
          setStoreError(errorMsg)
          onError?.(errorMsg)
          break

        case 'complete':
          setProcessing(false)
          setProcessingStep(null)
          // Clear GP job progress on completion
          {
            const { setGPJobProgress } = useAgentStore.getState()
            setGPJobProgress(null)
          }
          onComplete?.()
          break

        case 'processing':
          // Progress indicator - set processing state and step
          setProcessing(true)
          if (response.payload.step) {
            setProcessingStep(response.payload.step as string)
          }
          // Track GP job progress for spatial analysis
          if (response.payload.job_id) {
            const { setGPJobProgress } = useAgentStore.getState()
            setGPJobProgress({
              jobId: response.payload.job_id as string,
              status: 'executing',
              progress: response.payload.progress as number | undefined,
              message: response.payload.step as string | undefined,
            })
          }
          break

        case 'clarification':
          // Dispatch clarification to store for modal UI
          const clarification = response.payload as unknown as ClarificationPayload
          setPendingClarification(clarification)

          // Also add to conversation for context
          const clarificationText = clarification.message || 'Necesito más información.'
          addAssistantMessage(clarificationText)
          onNarration?.(clarificationText)

          // Stop processing indicator since we're waiting for user input
          setProcessing(false)
          setProcessingStep(null)
          break
      }
    } catch (e) {
      logger.error('Error parsing WebSocket message:', e)
    }
  }, [onNarration, onAction, onVisualization, onData, onError, onComplete, addAction, setVisualization, setSpotlightData, setSessionId, setStoreError, addAssistantMessage])

  // Schedule reconnection with exponential backoff
  const scheduleReconnect = useCallback(() => {
    if (!autoReconnect || !isMountedRef.current || intentionalDisconnectRef.current) {
      return
    }

    const attempt = reconnectAttemptRef.current

    if (attempt >= RECONNECT_CONFIG.maxRetries) {
      logger.error(`Max reconnection attempts (${RECONNECT_CONFIG.maxRetries}) exceeded`)
      // Clear pending message to avoid data loss on stale ref
      pendingMessageRef.current = null
      setReconnectState({
        attempt,
        isReconnecting: false,
        nextRetryAt: null
      })
      onReconnectFailed?.()
      setError('Unable to connect. Please check your network and try again.')
      return
    }

    const delay = calculateBackoffDelay(attempt)
    const nextRetryAt = new Date(Date.now() + delay)

    logger.log(`Scheduling reconnect attempt ${attempt + 1}/${RECONNECT_CONFIG.maxRetries} in ${Math.round(delay / 1000)}s`)

    const newState: ReconnectState = {
      attempt: attempt + 1,
      isReconnecting: true,
      nextRetryAt
    }
    setReconnectState(newState)
    onReconnecting?.(newState)

    reconnectTimeoutRef.current = setTimeout(() => {
      if (isMountedRef.current && !intentionalDisconnectRef.current) {
        reconnectAttemptRef.current++
        connect()
      }
    }, delay)
  }, [autoReconnect, onReconnecting, onReconnectFailed])

  // Connect to WebSocket
  const connect = useCallback(() => {
    // Prevent multiple simultaneous connections
    if (wsRef.current?.readyState === WebSocket.OPEN ||
        wsRef.current?.readyState === WebSocket.CONNECTING ||
        isConnectingRef.current) {
      return
    }

    isConnectingRef.current = true
    intentionalDisconnectRef.current = false

    try {
      logger.log('Connecting to WebSocket:', url)
      const ws = new WebSocket(url)

      ws.onopen = () => {
        if (!isMountedRef.current) {
          ws.close()
          return
        }
        logger.log('WebSocket connected')
        isConnectingRef.current = false
        setIsConnected(true)
        setConnected(true)
        setError(null)

        // Reset reconnection state on successful connection
        reconnectAttemptRef.current = 0
        setReconnectState({
          attempt: 0,
          isReconnecting: false,
          nextRetryAt: null
        })

        // Start heartbeat monitoring
        startHeartbeat()

        // Send initial session message
        ws.send(JSON.stringify({
          session_id: sessionIdRef.current
        }))

        // Send any pending message
        if (pendingMessageRef.current) {
          logger.log('Sending pending message:', pendingMessageRef.current.message)
          setTimeout(() => {
            if (ws.readyState === WebSocket.OPEN && pendingMessageRef.current) {
              ws.send(JSON.stringify({
                message: pendingMessageRef.current.message,
                arcgis_token: pendingMessageRef.current.arcgisToken || ''
              }))
              pendingMessageRef.current = null
            }
          }, 100)
        }
      }

      ws.onclose = (event) => {
        logger.log('WebSocket disconnected', event.code, event.reason)
        isConnectingRef.current = false
        setIsConnected(false)
        setConnected(false)
        wsRef.current = null
        clearTimers()

        // Clear processing state so the UI doesn't stay stuck on a spinner
        setProcessing(false)
        setProcessingStep(null)
        {
          const { setGPJobProgress } = useAgentStore.getState()
          setGPJobProgress(null)
        }

        // Don't reconnect on auth/session rejection (4001) — it will always fail
        if (event.code === 4001) {
          logger.warn('Session rejected by server (4001), not reconnecting')
          setError('Session expired. Please refresh the page.')
          return
        }

        // Schedule reconnection if not intentional and auto-reconnect is enabled
        if (!intentionalDisconnectRef.current && autoReconnect && isMountedRef.current) {
          scheduleReconnect()
        }
      }

      ws.onerror = (e) => {
        logger.error('WebSocket error:', e)
        isConnectingRef.current = false
        // Don't set error here - onclose will handle reconnection
        // Only set error if we're not going to reconnect
        if (!autoReconnect) {
          setError('Connection error')
        }
      }

      ws.onmessage = handleMessage

      wsRef.current = ws
    } catch (e) {
      logger.error('Failed to create WebSocket:', e)
      isConnectingRef.current = false

      // Schedule reconnection on connection failure
      if (autoReconnect && isMountedRef.current) {
        scheduleReconnect()
      } else {
        setError('Failed to connect')
      }
    }
  }, [url, handleMessage, setConnected, autoReconnect, scheduleReconnect, startHeartbeat, clearTimers])

  // Disconnect from WebSocket (intentional)
  const disconnect = useCallback(() => {
    intentionalDisconnectRef.current = true
    clearTimers()

    if (wsRef.current) {
      wsRef.current.close(1000, 'Client disconnect')  // Normal closure
      wsRef.current = null
    }

    isConnectingRef.current = false
    reconnectAttemptRef.current = 0
    setIsConnected(false)
    setConnected(false)
    setReconnectState({
      attempt: 0,
      isReconnecting: false,
      nextRetryAt: null
    })
  }, [setConnected, clearTimers])

  // Force reconnect (reset retry counter and connect immediately)
  const forceReconnect = useCallback(() => {
    disconnect()
    intentionalDisconnectRef.current = false
    reconnectAttemptRef.current = 0

    // Small delay to ensure clean state
    setTimeout(() => {
      if (isMountedRef.current) {
        connect()
      }
    }, 100)
  }, [disconnect, connect])

  // Send a raw JSON message (for sync events, etc.) without adding to conversation history
  const sendRawMessage = useCallback((type: string, payload: any) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type, payload }))
    }
  }, [])

  // Send message to agent (auto-connects if needed)
  const sendMessage = useCallback((message: string, arcgisToken?: string) => {
    // Add user message to conversation history
    addUserMessage(message)

    // If connected, send immediately
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({
        message,
        arcgis_token: arcgisToken || ''
      }))
      return true
    }

    // If not connected, queue message and connect
    logger.log('WebSocket not connected, queuing message and connecting...')
    pendingMessageRef.current = { message, arcgisToken }
    connect()
    return true
  }, [connect, addUserMessage])

  // Cleanup on unmount — reset intentionalDisconnectRef on mount
  // to fix StrictMode remount leaving it stuck as true
  useEffect(() => {
    isMountedRef.current = true
    intentionalDisconnectRef.current = false

    return () => {
      isMountedRef.current = false
      intentionalDisconnectRef.current = true
      clearTimers()
      if (wsRef.current) {
        wsRef.current.close()
        wsRef.current = null
      }
    }
  }, [clearTimers])

  // Update sessionId if external one changes
  useEffect(() => {
    if (externalSessionId && externalSessionId !== sessionIdRef.current) {
      sessionIdRef.current = externalSessionId
      setSessionId(externalSessionId)
    }
  }, [externalSessionId, setSessionId])

  // Auto-connect once if enabled
  useEffect(() => {
    if (autoConnect && !isConnected && !isConnectingRef.current && !reconnectState.isReconnecting) {
      connect()
    }
  }, [autoConnect, isConnected, reconnectState.isReconnecting, connect])

  return {
    isConnected,
    error,
    sessionId: sessionIdRef.current,
    reconnectState,
    connect,
    disconnect,
    forceReconnect,
    sendMessage,
    sendRawMessage,
  }
}
