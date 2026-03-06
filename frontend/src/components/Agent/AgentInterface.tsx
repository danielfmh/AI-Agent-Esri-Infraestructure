/**
 * Main agent interface component
 */

import { useState, useCallback, useRef, useEffect } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import type SceneView from '@arcgis/core/views/SceneView'
import { logger } from '../../utils/logger'
import { useAgentStore } from '../../stores/agentStore'
import { useAgentWebSocket } from '../../hooks/useAgentWebSocket'
import { useVoice } from '../../hooks/useVoice'
import { useArcGISAuth } from '../../hooks/useArcGISAuth'
import { useMapActions } from '../../hooks/useMapActions'
import { useSyncMapState } from '../../hooks/useSyncMapState'
import { MicButton, SpeakerButton } from '../UI/VoiceIndicator'
import { ClarificationModal } from '../UI/ClarificationModal'

interface AgentInterfaceProps {
  sceneView: SceneView | null
}

export function AgentInterface({ sceneView }: AgentInterfaceProps) {
  const [inputText, setInputText] = useState('')
  const [isExpanded, setIsExpanded] = useState(false)
  const [isMuted, setIsMuted] = useState(false)

  const {
    isConnected,
    isProcessing,
    pendingClarification,
    setPendingClarification,
    setListening,
    setProcessing,
    setNarration
  } = useAgentStore()

  // ArcGIS authentication (login/logout handled by UserMenu at top)
  const {
    accessToken,
    error: authError,
    signedSessionId,
  } = useArcGISAuth()

  const { sendMessage, sendRawMessage, connect, disconnect, isConnected: wsConnected } = useAgentWebSocket({
    sessionId: signedSessionId || undefined,  // Use signed session ID for backend comms
    onNarration: (text) => {
      setNarration(text)
      if (!isMuted) {
        speak(text)
      }
    },
    onAction: (action) => {
      logger.log('Action received:', action)
      // Execute action on the map using ref
      executeActionRef.current(action)
    },
    onComplete: () => {
      setProcessing(false)
    }
  })

  // Sync map state with backend (view changes, layer mutations)
  const syncCallbacks = useSyncMapState({
    sceneView,
    sendMessage: sendRawMessage,
    enabled: wsConnected,
    onUserInteraction: () => useAgentStore.getState().hideSpotlight(),
  })

  // Map actions executor (token is handled via esriConfig.request.interceptors in useArcGISAuth)
  const { executeAction } = useMapActions({ sceneView, syncCallbacks })

  // Keep ref updated to avoid stale closures
  const executeActionRef = useRef(executeAction)
  useEffect(() => {
    executeActionRef.current = executeAction
  }, [executeAction])

  const {
    isListening,
    transcript,
    interimTranscript,
    sttSupported,
    error: voiceError,
    speak,
    startListening,
    stopListening,
    isSpeaking
  } = useVoice({
    onTranscript: (text) => {
      if (text) {
        // Stop listening after receiving final transcript
        stopListening()
        setListening(false)
        handleSubmit(text)
      }
    }
  })

  // Update store with voice state
  const handleStartListening = useCallback(() => {
    startListening()
    setListening(true)
  }, [startListening, setListening])

  const handleStopListening = useCallback(() => {
    stopListening()
    setListening(false)
  }, [stopListening, setListening])

  const handleSubmit = useCallback((text: string) => {
    if (!text.trim()) return

    setProcessing(true)
    // Pass ArcGIS token for authenticated queries
    sendMessage(text, accessToken || undefined)
    setInputText('')
  }, [sendMessage, setProcessing, accessToken])

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      handleSubmit(inputText)
    }
  }

  return (
    <div className="flex flex-col items-end gap-3">
      {/* Floating transcript when listening and panel is closed */}
      <AnimatePresence>
        {isListening && !isExpanded && interimTranscript && (
          <motion.div
            initial={{ opacity: 0, x: 20 }}
            animate={{ opacity: 1, x: 0 }}
            exit={{ opacity: 0, x: 20 }}
            className="glass-panel px-4 py-2 max-w-xs"
          >
            <div className="flex items-center gap-2">
              <div className="w-2 h-2 rounded-full bg-geo-green animate-pulse" />
              <span className="text-sm text-gray-300 italic truncate">
                {interimTranscript}
              </span>
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Expandable chat panel */}
      <AnimatePresence>
        {isExpanded && (
          <motion.div
            initial={{ opacity: 0, y: 20, scale: 0.95 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 20, scale: 0.95 }}
            className="glass-panel w-80 p-4"
          >
            {/* Connection & Auth status */}
            <div className="flex items-center justify-between mb-3">
              <div className="flex items-center gap-2">
                <div
                  className={`w-2 h-2 rounded-full ${
                    isConnected ? 'bg-geo-green' : 'bg-gray-500'
                  }`}
                />
                <span className="text-xs text-gray-400">
                  {isConnected ? 'Conectado' : 'Desconectado'}
                </span>
              </div>

              <button
                onClick={() => isConnected ? disconnect() : connect()}
                className="text-xs text-geo-cyan hover:text-white transition-colors"
              >
                {isConnected ? 'Desconectar' : 'Conectar'}
              </button>
            </div>

            {/* Auth error */}
            {authError && (
              <div className="mb-3 p-2 bg-red-500/10 border border-red-500/30 rounded-lg">
                <span className="text-xs text-geo-red">{authError}</span>
              </div>
            )}

            {/* Text input */}
            <div className="relative">
              <textarea
                value={inputText}
                onChange={(e) => setInputText(e.target.value)}
                onKeyDown={handleKeyDown}
                placeholder="Escribe tu mensaje..."
                className="w-full h-20 px-3 py-2 bg-white/5 border border-white/10
                           rounded-lg text-white placeholder-gray-500 resize-none
                           focus:outline-none focus:border-geo-cyan/50"
              />

              {/* Send button */}
              <button
                onClick={() => handleSubmit(inputText)}
                disabled={!inputText.trim() || isProcessing}
                className="absolute bottom-2 right-2 p-2 rounded-lg
                           bg-geo-cyan/20 text-geo-cyan
                           hover:bg-geo-cyan/30 transition-colors
                           disabled:opacity-50 disabled:cursor-not-allowed"
              >
                <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2}
                    d="M12 19l9 2-9-18-9 18 9-2zm0 0v-8" />
                </svg>
              </button>
            </div>

            {/* Voice error */}
            {voiceError && (
              <div className="mt-3 p-2 bg-red-500/10 border border-red-500/30 rounded-lg">
                <span className="text-xs text-geo-red">{voiceError}</span>
              </div>
            )}

            {/* STT not supported warning */}
            {!sttSupported && (
              <div className="mt-3 p-2 bg-yellow-500/10 border border-yellow-500/30 rounded-lg">
                <span className="text-xs text-yellow-500">
                  Reconocimiento de voz no soportado en este navegador.
                  Usa Chrome o Edge para mejor experiencia.
                </span>
              </div>
            )}

            {/* Voice transcript - show interim while speaking, final when done */}
            {(interimTranscript || transcript) && (
              <div className="mt-3 p-2 bg-white/5 rounded-lg">
                <span className="text-xs text-gray-400">
                  {interimTranscript ? 'Escuchando: ' : 'Reconocido: '}
                </span>
                <span className={`text-sm ${interimTranscript ? 'text-gray-300 italic' : 'text-white'}`}>
                  {interimTranscript || transcript}
                </span>
              </div>
            )}
          </motion.div>
        )}
      </AnimatePresence>

      {/* Clarification Modal */}
      {pendingClarification && (
        <ClarificationModal
          clarification={pendingClarification}
          onRespond={(answer, originalQuestion) => {
            setPendingClarification(null)
            sendRawMessage('clarification_response', { answer, original_question: originalQuestion })
            setProcessing(true)
          }}
          onDismiss={() => setPendingClarification(null)}
        />
      )}

      {/* Control buttons */}
      <div className="flex items-center gap-3">
        {/* Toggle chat panel */}
        <motion.button
          whileHover={{ scale: 1.05 }}
          whileTap={{ scale: 0.95 }}
          onClick={() => setIsExpanded(!isExpanded)}
          className={`
            w-10 h-10 rounded-full flex items-center justify-center
            transition-colors
            ${isExpanded
              ? 'bg-geo-cyan/20 text-geo-cyan'
              : 'bg-white/10 text-gray-400 hover:bg-white/20'
            }
          `}
        >
          <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2}
              d="M8 12h.01M12 12h.01M16 12h.01M21 12c0 4.418-4.03 8-9 8a9.863 9.863 0 01-4.255-.949L3 20l1.395-3.72C3.512 15.042 3 13.574 3 12c0-4.418 4.03-8 9-8s9 3.582 9 8z" />
          </svg>
        </motion.button>

        {/* Speaker button */}
        <SpeakerButton
          isSpeaking={isSpeaking}
          isMuted={isMuted}
          onToggleMute={() => setIsMuted(!isMuted)}
        />

        {/* Microphone button */}
        <MicButton
          isListening={isListening}
          onClick={() => isListening ? handleStopListening() : handleStartListening()}
          disabled={isProcessing || !sttSupported}
        />
      </div>
    </div>
  )
}
