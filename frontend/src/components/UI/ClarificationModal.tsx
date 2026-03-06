/**
 * ClarificationModal - Visual dialog for agent clarification questions.
 *
 * Replaces the voice-only clarification flow with a clickable UI.
 * Full a11y: role="dialog", aria-modal, focus management, Escape to close.
 */

import { useState, useEffect, useRef, useCallback } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import type { ClarificationPayload } from '../../types/agent'

interface ClarificationModalProps {
  clarification: ClarificationPayload
  onRespond: (answer: string, originalQuestion: string) => void
  onDismiss: () => void
}

export function ClarificationModal({
  clarification,
  onRespond,
  onDismiss,
}: ClarificationModalProps) {
  const [customText, setCustomText] = useState('')
  const dialogRef = useRef<HTMLDivElement>(null)
  const firstOptionRef = useRef<HTMLButtonElement>(null)

  const question = clarification.questions?.[0]
  const questionText = question?.question || clarification.message || ''
  const options = question?.options || []

  // Focus the first option (or the dialog) on mount
  useEffect(() => {
    if (firstOptionRef.current) {
      firstOptionRef.current.focus()
    } else {
      dialogRef.current?.focus()
    }
  }, [])

  // Escape key closes
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && clarification.can_skip !== false) {
        onDismiss()
      }
    }
    document.addEventListener('keydown', handler)
    return () => document.removeEventListener('keydown', handler)
  }, [onDismiss, clarification.can_skip])

  const handleSelect = useCallback(
    (option: string) => {
      onRespond(option, questionText)
    },
    [onRespond, questionText],
  )

  const handleCustomSubmit = useCallback(() => {
    if (customText.trim()) {
      onRespond(customText.trim(), questionText)
    }
  }, [customText, onRespond, questionText])

  return (
    <AnimatePresence>
      <motion.div
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        exit={{ opacity: 0 }}
        className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm"
        onClick={(e) => {
          if (e.target === e.currentTarget && clarification.can_skip !== false) {
            onDismiss()
          }
        }}
      >
        <motion.div
          ref={dialogRef}
          role="dialog"
          aria-modal="true"
          aria-label={questionText}
          tabIndex={-1}
          initial={{ opacity: 0, y: 20, scale: 0.95 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          exit={{ opacity: 0, y: 20, scale: 0.95 }}
          className="glass-panel w-96 max-w-[90vw] p-6 outline-none"
        >
          {/* Question */}
          <p className="text-white text-sm leading-relaxed mb-4">
            {clarification.message}
          </p>

          {/* Option chips */}
          {options.length > 0 && (
            <div className="flex flex-wrap gap-2 mb-4">
              {options.map((option, idx) => (
                <button
                  key={option}
                  ref={idx === 0 ? firstOptionRef : undefined}
                  onClick={() => handleSelect(option)}
                  className="px-4 py-2 rounded-lg text-sm font-medium
                             bg-geo-cyan/10 text-geo-cyan border border-geo-cyan/30
                             hover:bg-geo-cyan/20 hover:border-geo-cyan/50
                             focus:outline-none focus:ring-2 focus:ring-geo-cyan/50
                             transition-colors"
                >
                  {option}
                </button>
              ))}
            </div>
          )}

          {/* Custom text input */}
          <div className="flex gap-2">
            <input
              type="text"
              value={customText}
              onChange={(e) => setCustomText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') handleCustomSubmit()
              }}
              placeholder="O escribe tu respuesta..."
              aria-label="Respuesta personalizada"
              className="flex-1 px-3 py-2 bg-white/5 border border-white/10
                         rounded-lg text-white text-sm placeholder-gray-500
                         focus:outline-none focus:border-geo-cyan/50"
            />
            <button
              onClick={handleCustomSubmit}
              disabled={!customText.trim()}
              className="px-4 py-2 rounded-lg text-sm font-medium
                         bg-geo-cyan/20 text-geo-cyan
                         hover:bg-geo-cyan/30 transition-colors
                         disabled:opacity-40 disabled:cursor-not-allowed
                         focus:outline-none focus:ring-2 focus:ring-geo-cyan/50"
            >
              Enviar
            </button>
          </div>
        </motion.div>
      </motion.div>
    </AnimatePresence>
  )
}
