import { ClipboardCheck, FileText, FlaskConical, LayoutDashboard } from 'lucide-react'

import { HealthPill } from '@/components/health-pill'
import type { HealthState } from '@/hooks/use-health'
import { cn } from '@/lib/utils'

/** The screens that exist today. */
export type View = 'sessions' | 'reports' | 'evaluation'

const NAV_ITEMS = [
  { view: 'sessions', label: 'Sessions', icon: LayoutDashboard },
  { view: 'reports', label: 'Reports', icon: FileText },
  { view: 'evaluation', label: 'Evaluation', icon: ClipboardCheck },
] as const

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

      </nav>

      <div className="mt-auto flex flex-col gap-3 border-t border-border px-5 py-4">
        <HealthPill state={health} />
        <p className="text-[11px] text-muted-foreground">
          Day 19 · Evaluation
          <br />
          Outcome totals and four checks over stored results.
        </p>
      </div>
    </aside>
  )
}
