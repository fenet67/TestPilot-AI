/**
 * Pure derivations from API rows into chart series.
 *
 * Every point comes from a value the server returned: session timestamps and
 * statuses, stored verdicts, recorded step durations. Nothing here invents,
 * smooths or extrapolates data.
 */

import type { PlanCaseStatus, PlannedCase, Session, SessionStatus, SessionStep } from '@/lib/api'

export type DayPoint = { day: string; label: string; count: number }

export type StatusPoint = {
  status: SessionStatus
  label: string
  count: number
  color: string
}

export type VerdictPoint = {
  status: PlanCaseStatus
  label: string
  count: number
  color: string
}

export type StepDurationPoint = { index: number; action: string; duration_ms: number }

const STATUS_ORDER: SessionStatus[] = [
  'created',
  'queued',
  'running',
  'completed',
  'failed',
  'cancelled',
]

const STATUS_META: Record<SessionStatus, { label: string; color: string }> = {
  created: { label: 'Created', color: 'var(--chart-1)' },
  queued: { label: 'Queued', color: 'var(--chart-5)' },
  running: { label: 'Running', color: 'var(--chart-3)' },
  completed: { label: 'Completed', color: 'var(--chart-2)' },
  failed: { label: 'Failed', color: 'var(--chart-4)' },
  cancelled: { label: 'Cancelled', color: 'var(--chart-muted)' },
}

const VERDICT_ORDER: PlanCaseStatus[] = ['passed', 'failed', 'skipped', 'pending']

const VERDICT_META: Record<PlanCaseStatus, { label: string; color: string }> = {
  passed: { label: 'Passed', color: 'var(--chart-2)' },
  failed: { label: 'Failed', color: 'var(--chart-4)' },
  skipped: { label: 'Skipped', color: 'var(--chart-muted)' },
  pending: { label: 'Pending', color: 'var(--chart-1)' },
}

/** `YYYY-MM-DD` for a local calendar day. */
function dayKey(date: Date): string {
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${date.getFullYear()}-${month}-${day}`
}

/**
 * Sessions created per local day, oldest first, ending today.
 * Sessions outside the window do not appear; days with no session are zero.
 */
export function sessionsByDay(sessions: Session[], days = 7, now = new Date()): DayPoint[] {
  const counts = new Map<string, number>()
  const points: DayPoint[] = []

  for (let offset = days - 1; offset >= 0; offset -= 1) {
    const date = new Date(now.getFullYear(), now.getMonth(), now.getDate() - offset)
    const key = dayKey(date)
    counts.set(key, 0)
    points.push({
      day: key,
      label: date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' }),
      count: 0,
    })
  }

  for (const session of sessions) {
    const timestamp = Date.parse(session.created_at)
    if (Number.isNaN(timestamp)) continue
    const key = dayKey(new Date(timestamp))
    if (counts.has(key)) counts.set(key, (counts.get(key) ?? 0) + 1)
  }

  for (const point of points) point.count = counts.get(point.day) ?? 0
  return points
}

/** Sessions per stored status, in a fixed order; statuses with no session are left out. */
export function sessionsByStatus(sessions: Session[]): StatusPoint[] {
  return STATUS_ORDER.map((status) => ({
    status,
    label: STATUS_META[status].label,
    count: sessions.filter((session) => session.status === status).length,
    color: STATUS_META[status].color,
  })).filter((point) => point.count > 0)
}

/** Stored case verdicts of one plan; a status with no case is left out. */
export function caseVerdicts(cases: PlannedCase[]): VerdictPoint[] {
  return VERDICT_ORDER.map((status) => ({
    status,
    label: VERDICT_META[status].label,
    count: cases.filter((item) => item.status === status).length,
    color: VERDICT_META[status].color,
  })).filter((point) => point.count > 0)
}

/** One point per recorded step, oldest first: the browser-reported duration. */
export function stepDurations(steps: SessionStep[]): StepDurationPoint[] {
  return [...steps]
    .sort((left, right) => left.index - right.index)
    .map((step) => ({ index: step.index, action: step.action, duration_ms: step.duration_ms }))
}
