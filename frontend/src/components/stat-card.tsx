import type { ComponentType } from 'react'

import { Card } from '@/components/ui/card'
import { cn } from '@/lib/utils'

type Tone = 'primary' | 'success' | 'warning' | 'danger'

const TONE_CLASS: Record<Tone, string> = {
  primary: 'bg-primary text-primary-foreground',
  success: 'bg-emerald-400/15 text-emerald-300',
  warning: 'bg-amber-400/15 text-amber-300',
  danger: 'bg-rose-400/15 text-rose-300',
}

type StatCardProps = {
  label: string
  value: number | string
  hint: string
  icon: ComponentType<{ className?: string }>
  tone: Tone
}

export function StatCard({ label, value, hint, icon: Icon, tone }: StatCardProps) {
  return (
    <Card className="gap-3 bg-gradient-to-b from-primary/[0.07] to-transparent p-5">
      <div className="flex items-start justify-between gap-3">
        <span className="text-[11px] font-medium tracking-[0.06em] text-muted-foreground uppercase">
          {label}
        </span>
        <span className={cn('flex size-8 items-center justify-center rounded-md', TONE_CLASS[tone])}>
          <Icon className="size-4" />
        </span>
      </div>
      <div className="flex items-baseline gap-2">
        <span className="text-2xl leading-none font-semibold tabular-nums">{value}</span>
        <span className="text-xs text-muted-foreground">{hint}</span>
      </div>
    </Card>
  )
}
