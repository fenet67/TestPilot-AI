import { Activity, CheckCircle2, FlaskConical, TriangleAlert } from 'lucide-react'
import { useMemo, useState } from 'react'

import { SessionsCharts } from '@/components/charts'
import { EvaluationScreen } from '@/components/evaluation-screen'
import { NewSessionDialog } from '@/components/new-session-dialog'
import { ReportsScreen } from '@/components/reports-screen'
import { SessionDetailDialog } from '@/components/session-detail-dialog'
import { SessionsPanel } from '@/components/sessions-panel'
import { Sidebar, type View } from '@/components/sidebar'
import { StatCard } from '@/components/stat-card'
import { SystemCard } from '@/components/system-card'
import { Topbar } from '@/components/topbar'
import { useHealth } from '@/hooks/use-health'
import { useSessions } from '@/hooks/use-sessions'
import type { Session } from '@/lib/api'

export default function App() {
  const health = useHealth()
  const { state: sessions, isRefreshing, refresh: refreshSessions, addSession } = useSessions()
  const [view, setView] = useState<View>('sessions')
  const [isCreateOpen, setCreateOpen] = useState(false)
  const [selected, setSelected] = useState<Session | null>(null)
  const [reportSessionId, setReportSessionId] = useState<string | null>(null)

  // A report needs a session; the newest one is a sensible default until the user picks.
  const activeReportId = reportSessionId ?? sessions.sessions[0]?.id ?? null

  const counts = useMemo(() => {
    const all = sessions.sessions
    return {
      total: all.length,
      active: all.filter((item) => item.status === 'running' || item.status === 'queued').length,
      completed: all.filter((item) => item.status === 'completed').length,
      attention: all.filter((item) => item.status === 'failed' || item.status === 'cancelled').length,
    }
  }, [sessions.sessions])

  function handleRefresh() {
    health.refresh()
    void refreshSessions()
  }

  function handleCreated(session: Session) {
    // Close the form before opening the detail view: leaving both mounted keeps
    // the submitted form (and its disabled "Creating…" state) on screen.
    setCreateOpen(false)
    addSession(session)
    setSelected(session)
  }

  function handleOpenReport(session: Session) {
    setSelected(null)
    setReportSessionId(session.id)
    setView('reports')
  }

  return (
    <div className="flex min-h-svh">
      <Sidebar health={health.state} view={view} onNavigate={setView} />

      <div className="flex min-w-0 flex-1 flex-col">
        <Topbar
          health={health.state}
          view={view}
          isRefreshing={isRefreshing}
          onRefresh={handleRefresh}
          onCreate={() => setCreateOpen(true)}
        />

        <main className="mx-auto flex w-full max-w-6xl flex-1 flex-col gap-6 px-4 py-7 sm:px-6">
          {view === 'sessions' ? (
            <>
              <div className="flex flex-col gap-1">
                <h1 className="flex items-center gap-2.5 text-xl font-semibold tracking-tight">
                  <span aria-hidden="true" className="h-5 w-1 rounded-full bg-primary" />
                  Testing sessions
                </h1>
                <p className="max-w-2xl text-[13px] text-muted-foreground">
                  Each session is one target plus one objective, run inside the limits the server
                  enforces. Counts and charts below are derived from the API, not stored
                  separately.
                </p>
              </div>

              <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
                <StatCard
                  label="Sessions"
                  value={counts.total}
                  hint="total"
                  icon={FlaskConical}
                  tone="primary"
                />
                <StatCard
                  label="Active"
                  value={counts.active}
                  hint="queued or running"
                  icon={Activity}
                  tone="warning"
                />
                <StatCard
                  label="Completed"
                  value={counts.completed}
                  hint="finished cleanly"
                  icon={CheckCircle2}
                  tone="success"
                />
                <StatCard
                  label="Attention"
                  value={counts.attention}
                  hint="failed or cancelled"
                  icon={TriangleAlert}
                  tone="danger"
                />
              </div>

              {sessions.sessions.length > 0 && (
                <SessionsCharts sessions={sessions.sessions} />
              )}

              <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_300px]">
                <SessionsPanel
                  state={sessions}
                  onSelect={setSelected}
                  onRefresh={() => void refreshSessions()}
                  onCreate={() => setCreateOpen(true)}
                />
                <SystemCard health={health.state} />
              </div>
            </>
          ) : view === 'evaluation' ? (
            <>
              <div className="flex flex-col gap-1">
                <h1 className="flex items-center gap-2.5 text-xl font-semibold tracking-tight">
                  <span aria-hidden="true" className="h-5 w-1 rounded-full bg-primary" />
                  Evaluation
                </h1>
                <p className="max-w-2xl text-[13px] text-muted-foreground">
                  Read only: outcome totals and four consistency checks computed by code from the
                  latest stored plan of each session, its verdicts, steps and bug reports. Nothing
                  here calls the model or touches a page.
                </p>
              </div>

              <EvaluationScreen />
            </>
          ) : (
            <>
              <div className="flex flex-col gap-1">
                <h1 className="flex items-center gap-2.5 text-xl font-semibold tracking-tight">
                  <span aria-hidden="true" className="h-5 w-1 rounded-full bg-primary" />
                  Reports
                </h1>
                <p className="max-w-2xl text-[13px] text-muted-foreground">
                  Read only: the stored plan, each case verdict, the failure analysis the code
                  classified, the bug reports built from it, and the steps the browser recorded.
                  The charts plot those stored values; nothing here calls the model.
                </p>
              </div>

              <ReportsScreen
                sessions={sessions.sessions}
                sessionsLoading={sessions.status === 'loading'}
                selectedSessionId={activeReportId}
                onSelect={setReportSessionId}
              />
            </>
          )}
        </main>
      </div>

      <NewSessionDialog
        open={isCreateOpen}
        onOpenChange={setCreateOpen}
        onCreated={handleCreated}
      />
      <SessionDetailDialog
        session={selected}
        onOpenChange={(open) => !open && setSelected(null)}
        onOpenReport={handleOpenReport}
      />
    </div>
  )
}
