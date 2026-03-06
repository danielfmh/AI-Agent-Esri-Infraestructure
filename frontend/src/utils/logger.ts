/**
 * Application logger — suppresses non-error output in production builds.
 *
 * Usage:
 *   import { logger } from '../utils/logger'
 *   logger.log('debug info')   // only in DEV
 *   logger.error('always logs') // always
 */

const isDev = import.meta.env.DEV

export const logger = {
  log: (...args: unknown[]) => {
    if (isDev) console.log(...args)
  },
  warn: (...args: unknown[]) => {
    if (isDev) console.warn(...args)
  },
  error: (...args: unknown[]) => {
    console.error(...args)
  },
  debug: (...args: unknown[]) => {
    if (isDev) console.debug(...args)
  },
}
