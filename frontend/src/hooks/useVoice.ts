/**
 * Combined voice hook for STT and TTS
 */

import { useState, useCallback, useEffect, useRef } from 'react'
import { logger } from '../utils/logger'

interface UseVoiceOptions {
  language?: string
  continuous?: boolean
  rate?: number
  pitch?: number
  volume?: number
  onTranscript?: (text: string) => void
  onSpeakStart?: () => void
  onSpeakEnd?: () => void
}

// Check for Web Speech API support
const SpeechRecognition =
  typeof window !== 'undefined'
    ? (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition
    : null

export function useVoice(options: UseVoiceOptions = {}) {
  const {
    language = 'es-ES',
    continuous = true, // Changed to true for continuous listening
    rate = 1,
    pitch = 1,
    volume = 1,
    onTranscript,
    onSpeakStart,
    onSpeakEnd
  } = options

  // STT state
  const [isListening, setIsListening] = useState(false)
  const [transcript, setTranscript] = useState('')
  const [interimTranscript, setInterimTranscript] = useState('')
  const [sttSupported, setSttSupported] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // TTS state
  const [isSpeaking, setIsSpeaking] = useState(false)
  const [voices, setVoices] = useState<SpeechSynthesisVoice[]>([])
  const [selectedVoice, setSelectedVoice] = useState<SpeechSynthesisVoice | null>(null)

  const recognitionRef = useRef<any>(null)
  const onTranscriptRef = useRef(onTranscript)
  const isListeningRef = useRef(false)
  const shouldRestartRef = useRef(false)

  // Keep callback ref updated
  onTranscriptRef.current = onTranscript

  // Initialize STT once
  useEffect(() => {
    if (!SpeechRecognition) {
      setSttSupported(false)
      setError('Speech recognition not supported in this browser')
      return
    }

    setSttSupported(true)

    const recognition = new SpeechRecognition()
    recognition.continuous = continuous
    recognition.interimResults = true
    recognition.lang = language
    recognition.maxAlternatives = 1

    recognition.onstart = () => {
      logger.log('Speech recognition started')
      setIsListening(true)
      isListeningRef.current = true
      setError(null)
    }

    const MAX_SPEECH_RESTARTS = 5
    let restartCount = 0

    recognition.onend = () => {
      logger.log('Speech recognition ended')
      setIsListening(false)
      isListeningRef.current = false
      setInterimTranscript('')

      // Auto-restart if should be listening (with backoff)
      if (shouldRestartRef.current && restartCount < MAX_SPEECH_RESTARTS) {
        restartCount++
        const delay = Math.min(100 * Math.pow(2, restartCount - 1), 5000)
        logger.log(`Restarting speech recognition (attempt ${restartCount}/${MAX_SPEECH_RESTARTS}) in ${delay}ms...`)
        setTimeout(() => {
          try {
            recognition.start()
          } catch (e) {
            logger.error('Failed to restart:', e)
          }
        }, delay)
      } else if (restartCount >= MAX_SPEECH_RESTARTS) {
        logger.warn('Max speech restart attempts reached, stopping')
        shouldRestartRef.current = false
      }
    }

    recognition.onerror = (event: any) => {
      logger.error('Speech recognition error:', event.error)

      // Handle specific errors
      if (event.error === 'no-speech') {
        // No speech detected, this is normal - restart if continuous (with backoff)
        if (shouldRestartRef.current && restartCount < MAX_SPEECH_RESTARTS) {
          restartCount++
          const delay = Math.min(100 * Math.pow(2, restartCount - 1), 5000)
          setTimeout(() => {
            try {
              recognition.start()
            } catch (e) {
              // Ignore
            }
          }, delay)
        }
        return
      }

      if (event.error === 'aborted') {
        // User or system aborted, don't show error
        return
      }

      if (event.error === 'network') {
        setError('Error de red. Verifica tu conexión a internet.')
      } else if (event.error === 'not-allowed') {
        setError('Permiso de micrófono denegado. Permite el acceso en la configuración del navegador.')
      } else {
        setError(`Error: ${event.error}`)
      }

      setIsListening(false)
      isListeningRef.current = false
      shouldRestartRef.current = false
    }

    recognition.onresult = (event: any) => {
      let interim = ''
      let final = ''

      for (let i = event.resultIndex; i < event.results.length; i++) {
        const text = event.results[i][0].transcript

        if (event.results[i].isFinal) {
          final += text
          // Reset restart counter on successful speech
          restartCount = 0
        } else {
          interim += text
        }
      }

      setInterimTranscript(interim)

      if (final) {
        const trimmedFinal = final.trim()
        logger.log('Final transcript:', trimmedFinal)
        setTranscript(trimmedFinal)
        onTranscriptRef.current?.(trimmedFinal)
      }
    }

    recognitionRef.current = recognition

    return () => {
      shouldRestartRef.current = false
      try {
        recognition.stop()
      } catch (e) {
        // Ignore
      }
    }
  }, [language, continuous]) // Removed onTranscript from deps

  // Initialize TTS
  useEffect(() => {
    if (typeof window === 'undefined') return

    const synth = window.speechSynthesis

    const loadVoices = () => {
      const availableVoices = synth.getVoices()
      setVoices(availableVoices)

      // Select Spanish voice
      const spanishVoice = availableVoices.find(
        (v) => v.lang.startsWith('es') && v.default
      ) || availableVoices.find((v) => v.lang.startsWith('es'))

      if (spanishVoice) {
        setSelectedVoice(spanishVoice)
      }
    }

    loadVoices()
    synth.onvoiceschanged = loadVoices

    return () => {
      synth.onvoiceschanged = null
      synth.cancel()
    }
  }, [])

  // STT functions
  const startListening = useCallback(() => {
    if (!recognitionRef.current) {
      setError('Speech recognition not available')
      return
    }

    if (isListeningRef.current) {
      logger.log('Already listening')
      return
    }

    setTranscript('')
    setInterimTranscript('')
    setError(null)
    shouldRestartRef.current = true

    try {
      recognitionRef.current.start()
    } catch (e: any) {
      if (e.message?.includes('already started')) {
        // Already running
        return
      }
      logger.error('Failed to start recognition:', e)
      setError('No se pudo iniciar el micrófono')
    }
  }, [])

  const stopListening = useCallback(() => {
    shouldRestartRef.current = false

    if (recognitionRef.current) {
      try {
        recognitionRef.current.stop()
      } catch (e) {
        // Ignore
      }
    }

    setIsListening(false)
    isListeningRef.current = false
  }, [])

  const resetTranscript = useCallback(() => {
    setTranscript('')
    setInterimTranscript('')
  }, [])

  // TTS functions
  const speak = useCallback(
    (text: string) => {
      if (!text || typeof window === 'undefined' || !window.speechSynthesis) return

      // Cancel any ongoing speech
      window.speechSynthesis.cancel()

      const utterance = new SpeechSynthesisUtterance(text)

      if (selectedVoice) {
        utterance.voice = selectedVoice
      }

      utterance.rate = rate
      utterance.pitch = pitch
      utterance.volume = volume
      utterance.lang = language

      utterance.onstart = () => {
        setIsSpeaking(true)
        onSpeakStart?.()
      }

      utterance.onend = () => {
        setIsSpeaking(false)
        onSpeakEnd?.()
      }

      utterance.onerror = () => {
        setIsSpeaking(false)
      }

      window.speechSynthesis.speak(utterance)
    },
    [selectedVoice, rate, pitch, volume, language, onSpeakStart, onSpeakEnd]
  )

  const stopSpeaking = useCallback(() => {
    if (typeof window !== 'undefined' && window.speechSynthesis) {
      window.speechSynthesis.cancel()
    }
    setIsSpeaking(false)
  }, [])

  const pauseSpeaking = useCallback(() => {
    if (typeof window !== 'undefined' && window.speechSynthesis) {
      window.speechSynthesis.pause()
    }
  }, [])

  const resumeSpeaking = useCallback(() => {
    if (typeof window !== 'undefined' && window.speechSynthesis) {
      window.speechSynthesis.resume()
    }
  }, [])

  return {
    // STT
    isListening,
    transcript,
    interimTranscript,
    sttSupported,
    error,
    startListening,
    stopListening,
    resetTranscript,

    // TTS
    isSpeaking,
    voices,
    selectedVoice,
    setSelectedVoice,
    speak,
    stopSpeaking,
    pauseSpeaking,
    resumeSpeaking
  }
}
