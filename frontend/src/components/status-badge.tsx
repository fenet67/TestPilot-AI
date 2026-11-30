import { Ban, CheckCircle2, Circle, Clock, Loader2, XCircle } from 'lucide-react'
import type { ComponentType } from 'react'

import { Badge } from '@/components/ui/badge'
import type { SessionStatus } from '@/lib/api'

type StatusMeta = {
  label: string
  variant: 'default' | 'primary' | 'success' | 'warning' | 'danger' | 'info'
  icon: ComponentType<{ className?: string }>
  spin?: boolean
}

const STATUS_META: Record<SessionStatus, StatusMeta> = {
  created: { label: 'Created', variant: 'default', icon: Circle },
  queued: { label: 'Queued', variant: 'info', icon: Clock },
  running: { label: 'Running', variant: 'warning', icon: Loader2, spin: true },
  completed: { label: 'Completed', variant: 'success', icon: CheckCircle2 },
  failed: { label: 'Failed', variant: 'danger', icon: XCircle },
  cancelled: { label: 'Cancelled', variant: 'default', icon: Ban },
}

export function StatusBadge({ status }: { status: SessionStatus }) {
  const meta = STATUS_META[status]
  const Icon = meta.icon

  return (
    <Badge variant={meta.variant}>
      <Icon className={meta.spin ? 'animate-spin' : undefined} />
      {meta.label}
    </Badge>
  )
}
