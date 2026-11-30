/** Presentation helpers shared by the dashboard components. */

const relative = new Intl.RelativeTimeFormat(undefined, { numeric: 'auto' })

const DIVISIONS: { amount: number; unit: Intl.RelativeTimeFormatUnit }[] = [
  { amount: 60, unit: 'second' },
  { amount: 60, unit: 'minute' },
  { amount: 24, unit: 'hour' },
  { amount: 7, unit: 'day' },
  { amount: 4.34524, unit: 'week' },
  { amount: 12, unit: 'month' },
  { amount: Number.POSITIVE_INFINITY, unit: 'year' },
]

/** "3 minutes ago" — falls back to the raw string if the date cannot be parsed. */
export function formatRelativeTime(value: string): string {
  const timestamp = Date.parse(value)
  if (Number.isNaN(timestamp)) return value

  let duration = (timestamp - Date.now()) / 1000
  for (const division of DIVISIONS) {
    if (Math.abs(duration) < division.amount) {
      return relative.format(Math.round(duration), division.unit)
    }
    duration /= division.amount
  }
  return value
}

/** Absolute local time, used in tooltips next to the relative label. */
export function formatAbsoluteTime(value: string): string {
  const timestamp = Date.parse(value)
  if (Number.isNaN(timestamp)) return value
  return new Date(timestamp).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

export type TargetParts = { host: string; path: string; full: string }

/** Split a target URL into something readable in a narrow table cell. */
export function splitTarget(url: string): TargetParts {
  try {
    const parsed = new URL(url)
    return {
      host: parsed.host,
      path: `${parsed.pathname}${parsed.search}`,
      full: url,
    }
  } catch {
    return { host: url, path: '', full: url }
  }
}

/** "20 steps · 5 min" for the limits column. */
export function formatLimits(maxSteps: number, maxDurationSeconds: number): string {
  const minutes = maxDurationSeconds / 60
  const duration = Number.isInteger(minutes) ? `${minutes} min` : `${maxDurationSeconds} s`
  return `${maxSteps} steps · ${duration}`
}
