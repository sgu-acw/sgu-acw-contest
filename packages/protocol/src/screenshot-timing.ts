import type { ScreenshotPolicy } from './types.js'

export function screenshotDelayRange({ interval_sec, jitter_sec }: Pick<ScreenshotPolicy, 'interval_sec' | 'jitter_sec'>) {
  const interval = Math.max(15, interval_sec)
  const jitter = Math.max(0, Math.min(jitter_sec, Math.floor(interval / 2)))
  return { min: Math.max(10, interval - jitter), max: interval + jitter }
}
