/**
 * Animated statistics display
 */

import { useEffect, useState, useRef } from 'react'
import { motion, AnimatePresence } from 'framer-motion'

interface StatsDisplayProps {
  value: number
  label: string
  unit?: string
  color?: string
  animate?: boolean
  duration?: number
  className?: string
}

export function StatsDisplay({
  value,
  label,
  unit = '',
  color = 'var(--color-cyan)',
  animate = true,
  duration = 1500,
  className = ''
}: StatsDisplayProps) {
  const [displayValue, setDisplayValue] = useState(animate ? 0 : value)
  const animationRef = useRef<number | null>(null)
  const startTimeRef = useRef<number | null>(null)

  useEffect(() => {
    if (!animate) {
      setDisplayValue(value)
      return
    }

    const startValue = displayValue
    const diff = value - startValue

    const animateValue = (timestamp: number) => {
      if (!startTimeRef.current) {
        startTimeRef.current = timestamp
      }

      const elapsed = timestamp - startTimeRef.current
      const progress = Math.min(elapsed / duration, 1)

      // Easing function (ease-out)
      const eased = 1 - Math.pow(1 - progress, 3)

      setDisplayValue(Math.round(startValue + diff * eased))

      if (progress < 1) {
        animationRef.current = requestAnimationFrame(animateValue)
      }
    }

    startTimeRef.current = null
    animationRef.current = requestAnimationFrame(animateValue)

    return () => {
      if (animationRef.current) {
        cancelAnimationFrame(animationRef.current)
      }
    }
  }, [value, animate, duration])

  return (
    <AnimatePresence mode="wait">
      <motion.div
        key={label}
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
        exit={{ opacity: 0, y: -20 }}
        className={`glass-panel p-6 text-center ${className}`}
      >
        {/* Large number */}
        <div
          className="text-6xl font-bold tabular-nums mb-2"
          style={{ color, textShadow: `0 0 30px ${color}50` }}
        >
          {displayValue.toLocaleString()}
          {unit && (
            <span className="text-2xl ml-1 text-gray-300">{unit}</span>
          )}
        </div>

        {/* Label */}
        <div className="text-sm text-gray-400 uppercase tracking-wider">
          {label}
        </div>
      </motion.div>
    </AnimatePresence>
  )
}

/**
 * Compact stat badge
 */
export function StatBadge({
  value,
  label,
  color = 'var(--color-cyan)'
}: {
  value: number | string
  label: string
  color?: string
}) {
  return (
    <div className="inline-flex items-center gap-2 px-3 py-1.5 rounded-full
                    bg-black/50 backdrop-blur-sm border border-white/10">
      <span className="font-semibold" style={{ color }}>
        {typeof value === 'number' ? value.toLocaleString() : value}
      </span>
      <span className="text-xs text-gray-400">{label}</span>
    </div>
  )
}

/**
 * Stats grid for multiple values
 */
interface StatItem {
  value: number
  label: string
  unit?: string
  color?: string
}

interface StatsGridProps {
  stats: StatItem[]
  columns?: 2 | 3 | 4
  className?: string
}

export function StatsGrid({ stats, columns = 2, className = '' }: StatsGridProps) {
  const gridCols = {
    2: 'grid-cols-2',
    3: 'grid-cols-3',
    4: 'grid-cols-4'
  }

  return (
    <div className={`grid gap-4 ${gridCols[columns]} ${className}`}>
      {stats.map((stat, index) => (
        <motion.div
          key={stat.label}
          initial={{ opacity: 0, scale: 0.9 }}
          animate={{ opacity: 1, scale: 1 }}
          transition={{ delay: index * 0.1 }}
          className="glass-panel p-4 text-center"
        >
          <div
            className="text-3xl font-bold tabular-nums mb-1"
            style={{ color: stat.color || 'var(--color-cyan)' }}
          >
            {stat.value.toLocaleString()}
            {stat.unit && (
              <span className="text-base ml-0.5 text-gray-400">{stat.unit}</span>
            )}
          </div>
          <div className="text-xs text-gray-400 uppercase tracking-wider">
            {stat.label}
          </div>
        </motion.div>
      ))}
    </div>
  )
}

/**
 * Progress stat with bar
 */
interface ProgressStatProps {
  value: number
  max: number
  label: string
  color?: string
}

export function ProgressStat({
  value,
  max,
  label,
  color = 'var(--color-cyan)'
}: ProgressStatProps) {
  const percentage = Math.min((value / max) * 100, 100)

  return (
    <div className="glass-panel p-4">
      <div className="flex justify-between items-center mb-2">
        <span className="text-sm text-gray-400">{label}</span>
        <span className="font-semibold" style={{ color }}>
          {value.toLocaleString()} / {max.toLocaleString()}
        </span>
      </div>
      <div className="h-2 bg-white/10 rounded-full overflow-hidden">
        <motion.div
          initial={{ width: 0 }}
          animate={{ width: `${percentage}%` }}
          transition={{ duration: 1, ease: 'easeOut' }}
          className="h-full rounded-full"
          style={{ backgroundColor: color }}
        />
      </div>
    </div>
  )
}
