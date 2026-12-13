import { FileText, FlaskConical, LayoutDashboard, Lock } from 'lucide-react'

import { HealthPill } from '@/components/health-pill'
import type { HealthState } from '@/hooks/use-health'
import { cn } from '@/lib/utils'

/** The screens that exist today. */
export type View = 'sessions' | 'reports'

const NAV_ITEMS = [
  { view: 'sessions', label: 'Sessions', icon: LayoutDashboard },
  { view: 'reports', label: 'Reports', icon: FileText },
] as const

/** Screens that are listed but not clickable yet. */
const UPCOMING = [{ label: 'Bug reports', day: 'Day 16' }]

type SidebarProps = {
  health: HealthState
  view: View
  onNavigate: (view: View) => void
}

export function Sidebar({ health, view, onNavigate }: SidebarProps) {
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
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon
          const isCurrent = item.view === view
          return (
            <button
              key={item.view}
              type="button"
              onClick={() => onNavigate(item.view)}
              aria-current={isCurrent ? 'page' : undefined}
              className={cn(
                'flex items-center gap-2.5 rounded-lg px-3 py-2 text-left text-[13px] transition-colors',
                isCurrent
                  ? 'bg-primary/15 font-medium text-primary'
                  : 'text-muted-foreground hover:bg-muted/60 hover:text-foreground',
              )}
            >
              <Icon className={cn('size-4', isCurrent && 'text-primary')} />
              {item.label}
            </button>
          )
        })}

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
          Day 15 · Reports
          <br />
          Plans and evidence are stored in PostgreSQL.
        </p>
      </div>
    </aside>
  )
}
