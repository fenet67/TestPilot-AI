import { FlaskConical, LayoutDashboard, Lock } from 'lucide-react'

import { HealthPill } from '@/components/health-pill'
import type { HealthState } from '@/hooks/use-health'
import { cn } from '@/lib/utils'

/** Screens that exist today. Everything else is listed but not clickable. */
const UPCOMING = [
  { label: 'Test runs', day: 'Day 12' },
  { label: 'Reports', day: 'Day 15' },
  { label: 'Bug reports', day: 'Day 16' },
]

export function Sidebar({ health }: { health: HealthState }) {
  return (
    <aside className="sticky top-0 hidden h-svh w-60 shrink-0 flex-col border-r border-border bg-card/40 lg:flex">
      <div className="flex items-center gap-2.5 px-5 py-5">
        <span className="flex size-8 items-center justify-center rounded-lg bg-gradient-to-br from-primary to-primary/60 text-primary-foreground shadow-lg shadow-primary/20">
          <FlaskConical className="size-4" />
        </span>
        <div className="leading-tight">
          <p className="text-sm font-semibold tracking-tight">TestPilot AI</p>
          <p className="text-[11px] text-muted-foreground">AI testing agent</p>
        </div>
      </div>

      <nav className="flex flex-col gap-1 px-3" aria-label="Main">
        <span
          aria-current="page"
          className="flex items-center gap-2.5 rounded-lg bg-primary/15 px-3 py-2 text-[13px] font-medium text-primary"
        >
          <LayoutDashboard className="size-4 text-primary" />
          Sessions
        </span>

        <p className="mt-5 mb-1 px-3 text-[10px] font-medium tracking-[0.08em] text-muted-foreground uppercase">
          Coming next
        </p>
        {UPCOMING.map((item) => (
          <span
            key={item.label}
            aria-disabled="true"
            title={`Scheduled for ${item.day}`}
            className={cn(
              'flex items-center justify-between gap-2 rounded-lg px-3 py-2 text-[13px]',
              'text-muted-foreground/60',
            )}
          >
            <span className="flex items-center gap-2.5">
              <Lock className="size-3.5" />
              {item.label}
            </span>
            <span className="text-[10px] text-muted-foreground/50">{item.day}</span>
          </span>
        ))}
      </nav>

      <div className="mt-auto flex flex-col gap-3 border-t border-border px-5 py-4">
        <HealthPill state={health} />
        <p className="text-[11px] text-muted-foreground">
          Day 5 · Dashboard
          <br />
          Sessions are in memory until Day 6.
        </p>
      </div>
    </aside>
  )
}
