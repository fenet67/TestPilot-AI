import { AlertTriangle, ChevronRight, FlaskConical, Plus, RefreshCw } from 'lucide-react'

import { StatusBadge } from '@/components/status-badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Skeleton } from '@/components/ui/skeleton'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import type { SessionsState } from '@/hooks/use-sessions'
import type { Session } from '@/lib/api'
import { formatLimits, formatRelativeTime, formatAbsoluteTime, splitTarget } from '@/lib/format'

type SessionsPanelProps = {
  state: SessionsState
  onSelect: (session: Session) => void
  onRefresh: () => void
  onCreate: () => void
}

export function SessionsPanel({ state, onSelect, onRefresh, onCreate }: SessionsPanelProps) {
  const isEmpty = state.status === 'ready' && state.sessions.length === 0

  return (
    <Card className="min-w-0">
      <CardHeader className="flex-row items-center justify-between gap-3 pb-3">
        <div className="flex flex-col gap-1">
          <CardTitle>Testing sessions</CardTitle>
          <CardDescription>
            {isEmpty
              ? 'Nothing queued yet.'
              : `${state.sessions.length} session${state.sessions.length === 1 ? '' : 's'}, newest first.`}
          </CardDescription>
        </div>
      </CardHeader>

      <CardContent className="p-0">
        {state.error && state.sessions.length > 0 && (
          <p
            role="alert"
            className="mx-5 mb-3 flex items-start gap-2 rounded-lg border border-rose-500/25 bg-rose-500/10 px-3 py-2 text-[12px] text-rose-300"
          >
            <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
            Could not refresh: {state.error}
          </p>
        )}

        {state.status === 'loading' && <LoadingRows />}

        {state.status === 'error' && (
          <div className="flex flex-col items-start gap-3 px-5 py-10">
            <p className="text-sm font-medium">The session list is unavailable</p>
            <p className="max-w-prose text-[13px] text-muted-foreground">{state.error}</p>
            <Button variant="outline" size="sm" onClick={onRefresh}>
              <RefreshCw />
              Try again
            </Button>
          </div>
        )}

        {isEmpty && (
          <div className="flex flex-col items-center gap-3 border-t border-border px-5 py-14 text-center">
            <span className="flex size-10 items-center justify-center rounded-full bg-primary/15 text-primary">
              <FlaskConical className="size-5" />
            </span>
            <div className="flex flex-col gap-1">
              <p className="text-sm font-medium">No sessions yet</p>
              <p className="max-w-sm text-[13px] text-muted-foreground">
                Point TestPilot at a site you own and describe what should be verified. The session is
                validated before anything is contacted.
              </p>
            </div>
            <Button size="sm" onClick={onCreate}>
              <Plus />
              Create a session
            </Button>
          </div>
        )}

        {state.status === 'ready' && state.sessions.length > 0 && (
          <Table>
            <TableHeader className="bg-primary/[0.05]">
              <TableRow className="hover:bg-transparent">
                <TableHead>Target</TableHead>
                <TableHead>Objective</TableHead>
                <TableHead>Status</TableHead>
                <TableHead className="hidden md:table-cell">Limits</TableHead>
                <TableHead className="hidden sm:table-cell">Created</TableHead>
                <TableHead className="w-10" />
              </TableRow>
            </TableHeader>
            <TableBody>
              {state.sessions.map((session) => {
                const target = splitTarget(session.url)
                return (
                  <TableRow key={session.id}>
                    <TableCell className="max-w-56">
                      <button
                        type="button"
                        onClick={() => onSelect(session)}
                        className="flex min-w-0 flex-col text-left"
                      >
                        <span className="truncate text-[13px] font-medium">{target.host}</span>
                        {target.path && target.path !== '/' && (
                          <span className="truncate font-mono text-[11px] text-muted-foreground">
                            {target.path}
                          </span>
                        )}
                      </button>
                    </TableCell>
                    <TableCell className="max-w-72">
                      <span className="line-clamp-2 text-[13px] text-muted-foreground">
                        {session.objective}
                      </span>
                    </TableCell>
                    <TableCell>
                      <StatusBadge status={session.status} />
                    </TableCell>
                    <TableCell className="hidden text-[12px] whitespace-nowrap text-muted-foreground md:table-cell">
                      {formatLimits(session.limits.max_steps, session.limits.max_duration_seconds)}
                    </TableCell>
                    <TableCell
                      className="hidden text-[12px] whitespace-nowrap text-muted-foreground sm:table-cell"
                      title={formatAbsoluteTime(session.created_at)}
                    >
                      {formatRelativeTime(session.created_at)}
                    </TableCell>
                    <TableCell>
                      <button
                        type="button"
                        onClick={() => onSelect(session)}
                        aria-label={`Open session for ${target.full}`}
                        className="rounded-md p-1 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
                      >
                        <ChevronRight className="size-4" />
                      </button>
                    </TableCell>
                  </TableRow>
                )
              })}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  )
}

function LoadingRows() {
  return (
    <div className="flex flex-col gap-3 border-t border-border px-5 py-4">
      {[0, 1, 2].map((row) => (
        <div key={row} className="flex items-center gap-4">
          <Skeleton className="h-4 w-1/3" />
          <Skeleton className="h-4 flex-1" />
          <Skeleton className="h-5 w-20 rounded-full" />
        </div>
      ))}
    </div>
  )
}
