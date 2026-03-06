/**
 * Voice state indicator component
 */

import { motion, AnimatePresence } from 'framer-motion'

interface VoiceIndicatorProps {
  isListening: boolean
  isSpeaking: boolean
  isProcessing: boolean
  processingStep?: string | null
  className?: string
}

export function VoiceIndicator({
  isListening,
  isSpeaking,
  isProcessing,
  processingStep,
  className = ''
}: VoiceIndicatorProps) {
  const getState = () => {
    if (isListening) return 'listening'
    if (isSpeaking) return 'speaking'
    if (isProcessing) return 'processing'
    return 'idle'
  }

  const state = getState()

  const stateConfig = {
    idle: {
      color: 'var(--text-muted)',
      showWaves: false,
      showIndicator: false
    },
    listening: {
      color: 'var(--color-green)',
      showWaves: true,
      showIndicator: true
    },
    speaking: {
      color: 'var(--color-cyan)',
      showWaves: true,
      showIndicator: true
    },
    processing: {
      color: 'var(--text-secondary)',
      showWaves: false,
      showIndicator: true
    }
  }

  const config = stateConfig[state]

  // Don't show anything when idle
  if (state === 'idle') return null

  return (
    <motion.div
      initial={{ opacity: 0, scale: 0.9 }}
      animate={{ opacity: 1, scale: 1 }}
      exit={{ opacity: 0, scale: 0.9 }}
      className={`flex items-center gap-2 ${className}`}
    >
      {/* Minimal indicator */}
      <div className="relative w-5 h-5 flex items-center justify-center">
        {config.showWaves ? (
          <VoiceWaves color={config.color} />
        ) : state === 'processing' ? (
          <ProcessingSpinner color={config.color} />
        ) : null}
      </div>

      {/* Processing step text */}
      {state === 'processing' && (
        <AnimatePresence mode="wait">
          {processingStep && (
            <motion.span
              key={processingStep}
              initial={{ opacity: 0, x: -4 }}
              animate={{ opacity: 1, x: 0 }}
              exit={{ opacity: 0, x: 4 }}
              transition={{ duration: 0.2 }}
              className="text-xs text-white/60 whitespace-nowrap"
            >
              {processingStep}
            </motion.span>
          )}
        </AnimatePresence>
      )}
    </motion.div>
  )
}

/**
 * Voice waves animation - minimal
 */
function VoiceWaves({ color }: { color: string }) {
  return (
    <div className="flex items-center gap-0.5 h-4">
      {[0, 1, 2].map((i) => (
        <motion.div
          key={i}
          className="w-0.5 rounded-full voice-wave"
          style={{
            backgroundColor: color,
            animationDelay: `${i * 0.15}s`
          }}
        />
      ))}
    </div>
  )
}

/**
 * Processing spinner - minimal
 */
function ProcessingSpinner({ color }: { color: string }) {
  return (
    <motion.div
      animate={{ rotate: 360 }}
      transition={{ duration: 1, repeat: Infinity, ease: 'linear' }}
      className="w-4 h-4 border border-white/20 rounded-full"
      style={{
        borderTopColor: color
      }}
    />
  )
}

/**
 * Microphone button with state
 */
interface MicButtonProps {
  isListening: boolean
  onClick: () => void
  disabled?: boolean
  className?: string
}

export function MicButton({
  isListening,
  onClick,
  disabled = false,
  className = ''
}: MicButtonProps) {
  return (
    <motion.button
      whileHover={{ scale: 1.05 }}
      whileTap={{ scale: 0.95 }}
      onClick={onClick}
      disabled={disabled}
      className={`
        relative w-14 h-14 rounded-full flex items-center justify-center
        transition-all duration-300
        ${isListening
          ? 'bg-geo-green glow-green'
          : 'bg-white/10 hover:bg-white/20'
        }
        ${disabled ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'}
        ${className}
      `}
    >
      {/* Microphone icon */}
      <svg
        className="w-6 h-6"
        fill="none"
        stroke={isListening ? 'white' : 'var(--text-muted)'}
        viewBox="0 0 24 24"
      >
        <path
          strokeLinecap="round"
          strokeLinejoin="round"
          strokeWidth={2}
          d="M19 11a7 7 0 01-7 7m0 0a7 7 0 01-7-7m7 7v4m0 0H8m4 0h4m-4-8a3 3 0 01-3-3V5a3 3 0 116 0v6a3 3 0 01-3 3z"
        />
      </svg>

      {/* Pulse ring when listening */}
      {isListening && (
        <motion.div
          initial={{ scale: 1, opacity: 0.5 }}
          animate={{ scale: 1.5, opacity: 0 }}
          transition={{ duration: 1, repeat: Infinity }}
          className="absolute inset-0 rounded-full bg-geo-green"
        />
      )}
    </motion.button>
  )
}

/**
 * Speaker button for TTS control
 */
interface SpeakerButtonProps {
  isSpeaking: boolean
  isMuted: boolean
  onToggleMute: () => void
  className?: string
}

export function SpeakerButton({
  isSpeaking,
  isMuted,
  onToggleMute,
  className = ''
}: SpeakerButtonProps) {
  return (
    <motion.button
      whileHover={{ scale: 1.05 }}
      whileTap={{ scale: 0.95 }}
      onClick={onToggleMute}
      className={`
        w-10 h-10 rounded-full flex items-center justify-center
        bg-white/10 hover:bg-white/20 transition-colors
        ${isSpeaking ? 'ring-2 ring-geo-cyan' : ''}
        ${className}
      `}
    >
      <svg
        className="w-5 h-5"
        fill="none"
        stroke={isMuted ? 'var(--color-red)' : 'var(--text-muted)'}
        viewBox="0 0 24 24"
      >
        {isMuted ? (
          <path
            strokeLinecap="round"
            strokeLinejoin="round"
            strokeWidth={2}
            d="M5.586 15H4a1 1 0 01-1-1v-4a1 1 0 011-1h1.586l4.707-4.707C10.923 3.663 12 4.109 12 5v14c0 .891-1.077 1.337-1.707.707L5.586 15z"
          />
        ) : (
          <path
            strokeLinecap="round"
            strokeLinejoin="round"
            strokeWidth={2}
            d="M15.536 8.464a5 5 0 010 7.072m2.828-9.9a9 9 0 010 12.728M5.586 15H4a1 1 0 01-1-1v-4a1 1 0 011-1h1.586l4.707-4.707C10.923 3.663 12 4.109 12 5v14c0 .891-1.077 1.337-1.707.707L5.586 15z"
          />
        )}
      </svg>
    </motion.button>
  )
}
