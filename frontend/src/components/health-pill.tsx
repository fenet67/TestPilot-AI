import { Activity, AlertTriangle } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { API_BASE_URL } from '@/lib/api'
import type { HealthState } from '@/hooks/use-health'
import { formatAbsoluteTime } from '@/lib/format'

/** Live backend indicator for the top bar. */
export function HealthPill({ state }: { state: HealthState }) {
  if (state.state === 'checking') {
    return (
      <Badge variant="default" title="Contacting the API">
        <span className="size-1.5 rounded-full bg-current animate-pulse" />
        Checking API
      </Badge>
    )
  }

  if (state.state === 'offline') {
    return (
      <Badge variant="danger" title={state.message}>
        <AlertTriangle />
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
      <Activity />
      {healthy ? 'API online' : 'API degraded'}
    </Badge>
  )
}
