/**
 * Narration panel with typewriter effect
 */

import { useEffect, useState, useRef } from 'react'
import { motion, AnimatePresence } from 'framer-motion'

interface NarrationPanelProps {
  text: string
  typingSpeed?: number
  className?: string
}

export function NarrationPanel({
  text,
  typingSpeed = 30,
  className = ''
}: NarrationPanelProps) {
  const [displayedText, setDisplayedText] = useState('')
  const [isTyping, setIsTyping] = useState(false)
  const textRef = useRef(text)
  const timeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => {
    // Clear previous timeout
    if (timeoutRef.current) {
      clearTimeout(timeoutRef.current)
    }

    // Reset if text changed completely
    if (text !== textRef.current) {
      setDisplayedText('')
      textRef.current = text
    }

    if (!text) {
      setIsTyping(false)
      return
    }

    setIsTyping(true)
    let index = 0

    const typeNextChar = () => {
      if (index < text.length) {
        setDisplayedText(text.slice(0, index + 1))
        index++
        timeoutRef.current = setTimeout(typeNextChar, typingSpeed)
      } else {
        setIsTyping(false)
      }
    }

    typeNextChar()

    return () => {
      if (timeoutRef.current) {
        clearTimeout(timeoutRef.current)
      }
    }
  }, [text, typingSpeed])

  if (!text) return null

  return (
    <AnimatePresence>
      <motion.div
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        exit={{ opacity: 0, y: 10 }}
        className={`${className}`}
      >
        {/* Narration text - clean, transparent, modern */}
        <p
          className="text-white text-base font-light leading-relaxed tracking-wide drop-shadow-lg"
          aria-live="polite"
          aria-atomic="true"
        >
          {displayedText}
          {isTyping && (
            <span className="inline-block w-0.5 h-4 ml-1 bg-white/70 animate-pulse" aria-hidden="true" />
          )}
        </p>
      </motion.div>
    </AnimatePresence>
  )
}

/**
 * Compact narration bubble
 */
export function NarrationBubble({ text }: { text: string }) {
  return (
    <motion.div
      initial={{ opacity: 0, scale: 0.9 }}
      animate={{ opacity: 1, scale: 1 }}
      className="inline-block max-w-sm px-4 py-2 rounded-2xl rounded-bl-sm
                 bg-geo-cyan/20 border border-geo-cyan/30"
    >
      <p className="text-sm text-white">{text}</p>
    </motion.div>
  )
}

/**
 * Message history display
 */
interface Message {
  id: string
  role: 'user' | 'agent'
  content: string
  timestamp: Date
}

interface MessageHistoryProps {
  messages: Message[]
  className?: string
}

export function MessageHistory({ messages, className = '' }: MessageHistoryProps) {
  const endRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages])

  return (
    <div className={`flex flex-col gap-3 overflow-y-auto ${className}`}>
      {messages.map((message) => (
        <motion.div
          key={message.id}
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          className={`flex ${
            message.role === 'user' ? 'justify-end' : 'justify-start'
          }`}
        >
          <div
            className={`max-w-[80%] px-4 py-2 rounded-2xl ${
              message.role === 'user'
                ? 'bg-geo-cyan/20 rounded-br-sm'
                : 'bg-white/10 rounded-bl-sm'
            }`}
          >
            <p className="text-sm text-white">{message.content}</p>
            <span className="text-xs text-gray-500 mt-1 block">
              {message.timestamp.toLocaleTimeString()}
            </span>
          </div>
        </motion.div>
      ))}
      <div ref={endRef} />
    </div>
  )
}
