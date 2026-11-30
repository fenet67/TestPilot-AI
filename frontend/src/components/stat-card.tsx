import type { ComponentType } from 'react'

import { Card } from '@/components/ui/card'
import { cn } from '@/lib/utils'

type Tone = 'neutral' | 'primary' | 'success' | 'warning' | 'danger'

const TONE_CLASS: Record<Tone, string> = {
  neutral: 'bg-muted text-muted-foreground',
  primary: 'bg-primary/10 text-primary',
  success: 'bg-emerald-500/10 text-emerald-300',
  warning: 'bg-amber-500/10 text-amber-300',
  danger: 'bg-rose-500/10 text-rose-300',
}

type StatCardProps = {
  label: string
  value: number
  hint: string
  icon: ComponentType<{ className?: string }>
  tone?: Tone
}

export function StatCard({ label, value, hint, icon: Icon, tone = 'neutral' }: StatCardProps) {
  return (
    <Card className="gap-3 p-5">
      <div className="flex items-start justify-between gap-3">
        <span className="text-[11px] font-medium tracking-[0.06em] text-muted-foreground uppercase">
          {label}
        </span>
        <span className={cn('rounded-md p-1.5', TONE_CLASS[tone])}>
          <Icon className="size-3.5" />
        </span>
      </div>
      <div className="flex items-baseline gap-2">
        <span className="text-2xl leading-none font-semibold tabular-nums">{value}</span>
        <span className="text-xs text-muted-foreground">{hint}</span>
      </div>
    </Card>
  )
}
