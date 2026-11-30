import { Badge } from '@/components/ui/badge'
import { API_BASE_URL } from '@/lib/api'
import type { HealthState } from '@/hooks/use-health'
import { formatAbsoluteTime } from '@/lib/format'

/** Blinking status dot: the only state indicator in the pill. */
function Dot({ className }: { className: string }) {
  return (
    <span
      aria-hidden="true"
      className={`size-1.5 shrink-0 rounded-full ${className}`}
    />
  )
}

/** Live backend indicator for the top bar. */
export function HealthPill({ state }: { state: HealthState }) {
  if (state.state === 'checking') {
    return (
      <Badge variant="default" title="Contacting the API">
        <Dot className="animate-pulse bg-amber-300" />
        Checking API
      </Badge>
    )
  }

  if (state.state === 'offline') {
    return (
      <Badge variant="danger" title={state.message}>
        <Dot className="bg-rose-400" />
        API offline
      </Badge>
    )
  }

  const healthy = state.health.status === 'ok'
  return (
    <Badge
      variant={healthy ? 'success' : 'warning'}
      title={`${API_BASE_URL} · checked ${formatAbsoluteTime(state.checkedAt.toISOString())}`}
    >
      <Dot className={healthy ? 'animate-pulse bg-emerald-400' : 'bg-amber-400'} />
      {healthy ? 'API online' : 'API degraded'}
    </Badge>
  )
}
