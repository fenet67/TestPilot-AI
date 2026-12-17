import { ArrowUpRight, Globe, Plus, RefreshCw } from 'lucide-react'

import { HealthPill } from '@/components/health-pill'
import type { View } from '@/components/sidebar'
import { Button } from '@/components/ui/button'
import type { HealthState } from '@/hooks/use-health'
import { API_BASE_URL } from '@/lib/api'

type TopbarProps = {
  health: HealthState
  view: View
  isRefreshing: boolean
  onRefresh: () => void
  onCreate: () => void
}

export function Topbar({ health, view, isRefreshing, onRefresh, onCreate }: TopbarProps) {
  return (
    <header className="sticky top-0 z-30 flex flex-wrap items-center justify-between gap-3 border-b border-border bg-background/80 px-4 py-3 backdrop-blur-md sm:px-6">
      <div className="flex items-center gap-2 text-[13px]">
        <span className="font-medium lg:hidden">TestPilot AI</span>
        <span className="hidden text-muted-foreground lg:inline">
          Workspace /{' '}
          {view === 'reports' ? 'Reports' : view === 'evaluation' ? 'Evaluation' : 'Sessions'}
        </span>
        <span className="lg:hidden">
          <HealthPill state={health} />
        </span>
      </div>

      <div className="flex items-center gap-2">
        <a
          href={`${API_BASE_URL}/docs`}
          target="_blank"
          rel="noreferrer"
          className="hidden items-center gap-1.5 rounded-md px-2 py-1 text-[12px] text-muted-foreground transition-colors hover:bg-muted hover:text-info sm:inline-flex"
        >
          <Globe className="size-3.5" />
          API docs
          <ArrowUpRight className="size-3" />
        </a>
        <Button variant="outline" size="sm" onClick={onRefresh} disabled={isRefreshing}>
          <RefreshCw className={isRefreshing ? 'animate-spin' : undefined} />
          {isRefreshing ? 'Refreshing' : 'Refresh'}
        </Button>
        <Button size="sm" onClick={onCreate}>
          <Plus />
          New session
        </Button>
      </div>
    </header>
  )
}
