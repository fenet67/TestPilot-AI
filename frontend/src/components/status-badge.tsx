import { Ban, CheckCircle2, Circle, Clock, Loader2, MinusCircle, XCircle } from 'lucide-react'
import type { ComponentType } from 'react'

import { Badge } from '@/components/ui/badge'
import type { PlanCaseStatus, PlanStatus, SessionStatus } from '@/lib/api'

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

const CASE_STATUS_META: Record<PlanCaseStatus, StatusMeta> = {
  pending: { label: 'Pending', variant: 'default', icon: Circle },
  passed: { label: 'Passed', variant: 'success', icon: CheckCircle2 },
  failed: { label: 'Failed', variant: 'danger', icon: XCircle },
  skipped: { label: 'Skipped', variant: 'default', icon: MinusCircle },
}

export function CaseStatusBadge({ status }: { status: PlanCaseStatus }) {
  const meta = CASE_STATUS_META[status]
  const Icon = meta.icon

  return (
    <Badge variant={meta.variant}>
      <Icon />
      {meta.label}
    </Badge>
  )
}

const PLAN_STATUS_META: Record<PlanStatus, StatusMeta> = {
  pending: { label: 'Pending', variant: 'default', icon: Circle },
  partial: { label: 'Partial', variant: 'warning', icon: Clock },
  passed: { label: 'Passed', variant: 'success', icon: CheckCircle2 },
  failed: { label: 'Failed', variant: 'danger', icon: XCircle },
}

export function PlanStatusBadge({ status }: { status: PlanStatus }) {
  const meta = PLAN_STATUS_META[status]
  const Icon = meta.icon

  return (
    <Badge variant={meta.variant}>
      <Icon />
      {meta.label}
    </Badge>
  )
}
