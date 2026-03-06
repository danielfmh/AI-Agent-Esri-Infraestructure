/**
 * SpotlightBanner - Minimal floating label for spotlight mode
 *
 * Displays when the agent returns exactly one location.
 * Shows title and attributes as clean text, positioned to the right of the point.
 */

import { useState, useEffect, useRef } from 'react'
import { useAgentStore } from '../../stores/agentStore'
import type { SpotlightAttribute } from '../../types/agent'

// Animation timings
const CAROUSEL_INTERVAL = 3500
const FADE_DURATION = 400
const ITEM_TRANSITION = 300

interface SpotlightBannerProps {
  screenPosition?: { x: number; y: number } | null
}

export function SpotlightBanner({ screenPosition }: SpotlightBannerProps) {
  const { spotlightData, isSpotlightVisible } = useAgentStore()
  const [currentIndex, setCurrentIndex] = useState(0)
  const [isItemTransitioning, setIsItemTransitioning] = useState(false)
  const [isVisible, setIsVisible] = useState(false)
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null)

  const attributes = spotlightData?.attributes || []

  // Fade in on mount
  useEffect(() => {
    if (isSpotlightVisible && spotlightData) {
      const timer = setTimeout(() => setIsVisible(true), 50)
      return () => clearTimeout(timer)
    } else {
      setIsVisible(false)
    }
  }, [isSpotlightVisible, spotlightData])

  // Auto-advance carousel
  useEffect(() => {
    if (!isSpotlightVisible || attributes.length <= 1) {
      return
    }

    intervalRef.current = setInterval(() => {
      setIsItemTransitioning(true)
      setTimeout(() => {
        setCurrentIndex((prev) => (prev + 1) % attributes.length)
        setIsItemTransitioning(false)
      }, ITEM_TRANSITION / 2)
    }, CAROUSEL_INTERVAL)

    return () => {
      if (intervalRef.current) {
        clearInterval(intervalRef.current)
      }
    }
  }, [isSpotlightVisible, attributes.length])

  // Reset on new data
  useEffect(() => {
    setCurrentIndex(0)
  }, [spotlightData])

  if (!isSpotlightVisible || !spotlightData) {
    return null
  }

  const currentAttribute: SpotlightAttribute | undefined = attributes[currentIndex]

  // Position to the RIGHT of the point with offset
  const positionStyle: React.CSSProperties = screenPosition
    ? {
        position: 'absolute',
        left: `${screenPosition.x + 24}px`,
        top: `${screenPosition.y}px`,
        transform: 'translateY(-50%)',
      }
    : {
        position: 'absolute',
        bottom: '140px',
        left: '50%',
        transform: 'translateX(-50%)',
      }

  return (
    <div
      className="pointer-events-none z-40"
      style={{
        ...positionStyle,
        opacity: isVisible ? 1 : 0,
        transform: `${positionStyle.transform} ${isVisible ? 'translateX(0)' : 'translateX(-8px)'}`,
        transition: `opacity ${FADE_DURATION}ms ease-out, transform ${FADE_DURATION}ms ease-out`,
      }}
    >
      {/* Connector line */}
      {screenPosition && (
        <div
          className="absolute right-full top-1/2 -translate-y-1/2 w-4 h-px"
          style={{
            background: 'linear-gradient(90deg, transparent, rgba(255,255,255,0.4))',
          }}
        />
      )}

      {/* Content - transparent, text only */}
      <div className="text-left whitespace-nowrap">
        {/* Title */}
        <h3
          className="text-white font-bold text-2xl leading-tight"
          style={{
            fontFamily: 'Inter, system-ui, sans-serif',
            textShadow: '0 2px 12px rgba(0,0,0,0.9), 0 0 30px rgba(0,0,0,0.6)',
            letterSpacing: '0.02em',
          }}
        >
          {spotlightData.title}
        </h3>

        {/* Current attribute */}
        {currentAttribute && (
          <div
            className="mt-2"
            style={{
              opacity: isItemTransitioning ? 0 : 1,
              transform: isItemTransitioning ? 'translateY(-4px)' : 'translateY(0)',
              transition: `all ${ITEM_TRANSITION / 2}ms ease-out`,
            }}
          >
            <span
              className="text-white/60 text-base"
              style={{
                fontFamily: 'Inter, system-ui, sans-serif',
                textShadow: '0 2px 6px rgba(0,0,0,0.8)',
              }}
            >
              {currentAttribute.label}:{' '}
            </span>
            <span
              className="text-white/90 text-base font-medium"
              style={{
                fontFamily: 'Inter, system-ui, sans-serif',
                textShadow: '0 2px 6px rgba(0,0,0,0.8)',
              }}
            >
              {currentAttribute.value}
            </span>
          </div>
        )}

        {/* Dots indicator for multiple attributes */}
        {attributes.length > 1 && (
          <div
            className="flex gap-1.5 mt-3 pointer-events-auto"
            role="tablist"
            aria-label="Atributos del spotlight"
          >
            {attributes.map((attr, idx) => (
              <button
                key={idx}
                role="tab"
                aria-selected={idx === currentIndex}
                aria-label={`${attr.label}: ${attr.value}`}
                className="w-1.5 h-1.5 rounded-full transition-all duration-200 p-0 border-0 cursor-pointer"
                style={{
                  backgroundColor: idx === currentIndex ? 'rgba(255,255,255,0.9)' : 'rgba(255,255,255,0.35)',
                  boxShadow: idx === currentIndex ? '0 0 6px rgba(255,255,255,0.6)' : 'none',
                }}
                onClick={() => setCurrentIndex(idx)}
                onKeyDown={(e) => {
                  if (e.key === 'ArrowRight') {
                    e.preventDefault()
                    setCurrentIndex((idx + 1) % attributes.length)
                  } else if (e.key === 'ArrowLeft') {
                    e.preventDefault()
                    setCurrentIndex((idx - 1 + attributes.length) % attributes.length)
                  }
                }}
              />
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

export default SpotlightBanner
