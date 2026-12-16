import { AlertTriangle, Bug, FileText, RefreshCw } from 'lucide-react'
import type { ReactNode } from 'react'

import { ReportCharts } from '@/components/charts'
import { CaseStatusBadge, PlanStatusBadge, StatusBadge } from '@/components/status-badge'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Skeleton } from '@/components/ui/skeleton'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { useReport, type ReportState } from '@/hooks/use-report'
import type {
  BugReport,
  BugSeverity,
  CasePriority,
  FailureClass,
  PlannedCase,
  Session,
  SessionStep,
} from '@/lib/api'
import { formatAbsoluteTime, formatRelativeTime, splitTarget } from '@/lib/format'
import { cn } from '@/lib/utils'

const FAILURE_META: Record<FailureClass, { label: string; variant: 'danger' | 'warning' | 'info' }> = {
  application_bug: { label: 'Application bug', variant: 'danger' },
  test_assumption: { label: 'Test assumption', variant: 'warning' },
  automation_error: { label: 'Automation error', variant: 'info' },
}

const PRIORITY_VARIANT: Record<CasePriority, 'danger' | 'warning' | 'default'> = {
  high: 'danger',
  medium: 'warning',
  low: 'default',
}

const SEVERITY_META: Record<BugSeverity, { label: string; variant: 'danger' | 'warning' | 'info' }> = {
  critical: { label: 'Critical', variant: 'danger' },
  high: { label: 'High', variant: 'danger' },
  medium: { label: 'Medium', variant: 'warning' },
  low: { label: 'Low', variant: 'info' },
}

type ReportsScreenProps = {
  sessions: Session[]
  sessionsLoading: boolean
  selectedSessionId: string | null
  onSelect: (sessionId: string) => void
}

/**
 * The report screen: one session's stored plan, case verdicts, failure analysis and
 * evidence steps. It reads the API only — it never plans, evaluates or analyses.
 */
export function ReportsScreen({
  sessions,
  sessionsLoading,
  selectedSessionId,
  onSelect,
}: ReportsScreenProps) {
  const { state, reload } = useReport(selectedSessionId)
  const session = sessions.find((item) => item.id === selectedSessionId) ?? null

  if (sessionsLoading && sessions.length === 0) return <LoadingReport />
  if (sessions.length === 0) return <NoSessions />

  return (
    <div className="grid items-start gap-6 xl:grid-cols-[290px_minmax(0,1fr)]">
      <Card className="min-w-0">
        <CardHeader className="pb-3">
          <CardTitle>Reports</CardTitle>
          <CardDescription>Pick a session to read its stored results.</CardDescription>
        </CardHeader>
        <CardContent className="p-0">
          <ul className="border-t border-border">
            {sessions.map((item) => {
              const target = splitTarget(item.url)
              const isSelected = item.id === selectedSessionId
              return (
                <li key={item.id} className="border-b border-border last:border-b-0">
                  <button
                    type="button"
                    onClick={() => onSelect(item.id)}
                    aria-current={isSelected ? 'true' : undefined}
                    className={cn(
                      'flex w-full flex-col gap-1.5 px-5 py-3 text-left transition-colors',
                      isSelected ? 'bg-primary/10' : 'hover:bg-muted/60',
                    )}
                  >
                    <span className="flex items-center justify-between gap-2">
                      <span className="text-[13px] font-medium">{target.host}</span>
                      <StatusBadge status={item.status} />
                    </span>
                    <span className="line-clamp-1 text-[12px] text-muted-foreground">
                      {item.objective}
                    </span>
                    <span
                      className="text-[11px] text-muted-foreground/80"
                      title={formatAbsoluteTime(item.updated_at)}
                    >
                      Updated {formatRelativeTime(item.updated_at)}
                    </span>
                  </button>
                </li>
              )
            })}
          </ul>
        </CardContent>
      </Card>

      {session === null ? (
        <Card>
          <CardContent className="px-5 py-10 text-[13px] text-muted-foreground">
            Select a session to read its report.
          </CardContent>
        </Card>
      ) : (
        <ReportBody state={state} session={session} onReload={reload} />
      )}
    </div>
  )
}

function ReportBody({
  state,
  session,
  onReload,
}: {
  state: ReportState
  session: Session
  onReload: () => void
}) {
  if (state.status === 'loading' || state.status === 'idle') {
    return (
      <Card>
        <CardContent className="flex flex-col gap-3 px-5 py-6">
          <Skeleton className="h-5 w-1/3" />
          <Skeleton className="h-4 w-2/3" />
          <Skeleton className="h-24 w-full" />
        </CardContent>
      </Card>
    )
  }

  if (state.status === 'error') {
    return (
      <Card>
        <CardContent className="flex flex-col items-start gap-3 px-5 py-10">
          <p className="flex items-center gap-2 text-sm font-medium">
            <AlertTriangle className="size-4 text-rose-300" />
            The report could not be loaded
          </p>
          <p className="max-w-prose text-[13px] text-muted-foreground">{state.error}</p>
          <Button variant="outline" size="sm" onClick={onReload}>
            <RefreshCw />
            Try again
          </Button>
        </CardContent>
      </Card>
    )
  }

  if (state.status === 'missing') {
    return (
      <Card>
        <CardHeader>
          <CardTitle className="flex flex-wrap items-center gap-2">
            No plan for this session
            <StatusBadge status={session.status} />
          </CardTitle>
          <CardDescription>{session.objective}</CardDescription>
        </CardHeader>
        <CardContent>
          <p className="text-[13px] text-muted-foreground">
            A report exists once the session has a stored plan. Ask the model for one with{' '}
            <code className="rounded bg-muted px-1 py-0.5 font-mono text-[11px]">
              POST /sessions/&#123;id&#125;/plan
            </code>
            , then run the session and evaluate its cases.
          </p>
        </CardContent>
      </Card>
    )
  }

  const { plan, steps, bugReports } = state
  const cases = plan.plan.test_cases
  const analysedBugs = cases.filter((item) => item.failure_class === 'application_bug').length
  const counts = {
    passed: cases.filter((item) => item.status === 'passed').length,
    failed: cases.filter((item) => item.status === 'failed').length,
    skipped: cases.filter((item) => item.status === 'skipped').length,
    pending: cases.filter((item) => item.status === 'pending').length,
  }

  return (
    <div className="flex min-w-0 flex-col gap-6">
      <Card>
        <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3 pb-3">
          <div className="flex min-w-0 flex-col gap-1">
            <CardTitle className="break-all">{session.url}</CardTitle>
            <CardDescription>{session.objective}</CardDescription>
          </div>
          <div className="flex items-center gap-2">
            <StatusBadge status={session.status} />
            <Button variant="outline" size="sm" onClick={onReload}>
              <RefreshCw />
              Reload
            </Button>
          </div>
        </CardHeader>
        <CardContent>
          <dl className="grid gap-x-6 gap-y-3 sm:grid-cols-2 lg:grid-cols-3">
            <Meta label="Plan version">v{plan.version}</Meta>
            <Meta label="Plan status">
              <PlanStatusBadge status={plan.status} />
            </Meta>
            <Meta label="Cases">
              {cases.length} · {counts.passed} passed · {counts.failed} failed ·{' '}
              {counts.skipped} skipped · {counts.pending} pending
            </Meta>
            <Meta label="Planned by">{plan.model}</Meta>
            <Meta label="Evaluated by">{plan.evaluated_by_model ?? 'Not evaluated yet'}</Meta>
            <Meta label="Plan notes">
              {plan.knowledge_note_titles.length > 0
                ? plan.knowledge_note_titles.join(', ')
                : 'No note retrieved'}
            </Meta>
            <Meta label="Plan created">
              {formatRelativeTime(plan.created_at)} · {formatAbsoluteTime(plan.created_at)}
            </Meta>
          </dl>
          <p className="mt-4 border-t border-border pt-4 text-[13px] leading-relaxed">
            {plan.plan.summary}
          </p>
        </CardContent>
      </Card>

      <ReportCharts cases={cases} steps={steps} />

      {(bugReports.reports.length > 0 || analysedBugs > 0) && (
        <BugReportsCard reports={bugReports.reports} analysedBugs={analysedBugs} />
      )}

      <Card>
        <CardHeader className="pb-3">
          <CardTitle>Test cases</CardTitle>
          <CardDescription>
            {cases.length} case{cases.length === 1 ? '' : 's'} in plan v{plan.version}, in plan
            order.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          {cases.map((item) => (
            <CaseBlock key={item.case_id} plannedCase={item} />
          ))}
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="pb-3">
          <CardTitle>Evidence steps</CardTitle>
          <CardDescription>
            {steps.length === 0
              ? 'No step was recorded for this session.'
              : `${steps.length} step${steps.length === 1 ? '' : 's'}, oldest first. A case cites the steps its verdict relied on.`}
          </CardDescription>
        </CardHeader>
        {steps.length > 0 && (
          <CardContent className="p-0">
            <StepsTable steps={steps} />
          </CardContent>
        )}
      </Card>
    </div>
  )
}

function BugReportsCard({
  reports,
  analysedBugs,
}: {
  reports: BugReport[]
  analysedBugs: number
}) {
  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2">
          <Bug className="size-4 text-rose-300" />
          Bug reports
        </CardTitle>
        <CardDescription>
          {reports.length === 0
            ? `${analysedBugs} analysed application bug${analysedBugs === 1 ? '' : 's'} — no report generated yet.`
            : `${reports.length} report${reports.length === 1 ? '' : 's'} built only from stored evidence.`}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {reports.length === 0 ? (
          <p className="text-[13px] text-muted-foreground">
            Generate one from the stored analysis with{' '}
            <code className="rounded bg-muted px-1 py-0.5 font-mono text-[11px]">
              POST /sessions/&#123;id&#125;/plan/bug-reports
            </code>
            . It reads stored rows only and does not call the model.
          </p>
        ) : (
          reports.map((report) => <BugReportBlock key={report.id} report={report} />)
        )}
      </CardContent>
    </Card>
  )
}

function BugReportBlock({ report }: { report: BugReport }) {
  const severity = SEVERITY_META[report.severity]

  return (
    <div className="rounded-lg border border-border bg-background/40 p-3.5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="flex min-w-0 gap-2 text-[13px] font-medium">
          <span className="font-mono text-[11px] text-muted-foreground">
            {report.position + 1}
          </span>
          <span className="break-words">{report.title}</span>
        </p>
        <Badge variant={severity.variant}>{severity.label}</Badge>
      </div>

      <dl className="mt-2.5 grid gap-2 sm:grid-cols-2">
        <div className="flex flex-col gap-0.5">
          <dt className="text-[10px] tracking-[0.08em] text-muted-foreground uppercase">
            Expected
          </dt>
          <dd className="text-[12.5px] text-muted-foreground">{report.expected_behavior}</dd>
        </div>
        <div className="flex flex-col gap-0.5">
          <dt className="text-[10px] tracking-[0.08em] text-muted-foreground uppercase">
            Actual
          </dt>
          <dd className="whitespace-pre-line text-[12.5px] text-muted-foreground">
            {report.actual_behavior}
          </dd>
        </div>
      </dl>

      {report.reproduction_steps.length > 0 && (
        <div className="mt-3">
          <p className="text-[10px] tracking-[0.08em] text-muted-foreground uppercase">
            Reproduction steps
          </p>
          <ol className="mt-1 flex list-decimal flex-col gap-0.5 pl-4 text-[12.5px]">
            {report.reproduction_steps.map((step) => (
              <li key={step}>{step}</li>
            ))}
          </ol>
        </div>
      )}

      {report.evidence_step_indexes.length > 0 && (
        <p className="mt-2 font-mono text-[11px] text-muted-foreground">
          evidence from step{report.evidence_step_indexes.length === 1 ? '' : 's'}{' '}
          {report.evidence_step_indexes.join(', ')} · generated{' '}
          {formatRelativeTime(report.created_at)}
        </p>
      )}

      <p className="mt-2 rounded-md border border-border bg-muted/30 p-3 text-[12.5px] leading-relaxed">
        {report.analysis}
      </p>
    </div>
  )
}

function Meta({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <dt className="text-[10px] tracking-[0.08em] text-muted-foreground uppercase">{label}</dt>
      <dd className="text-[12.5px] break-words">{children}</dd>
    </div>
  )
}

function CaseBlock({ plannedCase }: { plannedCase: PlannedCase }) {
  const failure = plannedCase.failure_class ? FAILURE_META[plannedCase.failure_class] : null

  return (
    <div className="rounded-lg border border-border bg-background/40 p-3.5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="flex min-w-0 gap-2 text-[13px] font-medium">
          <span className="font-mono text-[11px] text-muted-foreground">
            {plannedCase.position + 1}
          </span>
          <span className="break-words">{plannedCase.title}</span>
        </p>
        <div className="flex shrink-0 items-center gap-1.5">
          <Badge variant={PRIORITY_VARIANT[plannedCase.priority]}>
            {plannedCase.priority} priority
          </Badge>
          <CaseStatusBadge status={plannedCase.status} />
        </div>
      </div>

      <dl className="mt-2.5 grid gap-2 sm:grid-cols-2">
        <div className="flex flex-col gap-0.5">
          <dt className="text-[10px] tracking-[0.08em] text-muted-foreground uppercase">Goal</dt>
          <dd className="text-[12.5px] text-muted-foreground">{plannedCase.goal}</dd>
        </div>
        <div className="flex flex-col gap-0.5">
          <dt className="text-[10px] tracking-[0.08em] text-muted-foreground uppercase">
            Expected outcome
          </dt>
          <dd className="text-[12.5px] text-muted-foreground">{plannedCase.expected_outcome}</dd>
        </div>
      </dl>

      {plannedCase.note && (
        <p className="mt-2.5 text-[12px] text-muted-foreground">
          <span className="font-medium text-foreground/80">Verdict note:</span> {plannedCase.note}
        </p>
      )}

      {plannedCase.evidence_step_indexes.length > 0 && (
        <p className="mt-1.5 font-mono text-[11px] text-muted-foreground">
          cites step{plannedCase.evidence_step_indexes.length === 1 ? '' : 's'}{' '}
          {plannedCase.evidence_step_indexes.join(', ')}
        </p>
      )}

      {failure && (
        <div className="mt-3 rounded-md border border-border bg-muted/30 p-3">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant={failure.variant}>{failure.label}</Badge>
            {plannedCase.failure_analyzed_at && (
              <span className="text-[11px] text-muted-foreground">
                analysed {formatRelativeTime(plannedCase.failure_analyzed_at)}
              </span>
            )}
          </div>
          {plannedCase.failure_explanation && (
            <p className="mt-2 text-[12.5px] leading-relaxed">
              {plannedCase.failure_explanation}
            </p>
          )}
        </div>
      )}
    </div>
  )
}

function StepsTable({ steps }: { steps: SessionStep[] }) {
  return (
    <Table>
      <TableHeader className="bg-primary/[0.05]">
        <TableRow className="hover:bg-transparent">
          <TableHead className="w-10">#</TableHead>
          <TableHead>Action</TableHead>
          <TableHead className="hidden md:table-cell">Page</TableHead>
          <TableHead>Reported</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {steps.map((step) => {
          const observation = step.observation
          return (
            <TableRow key={step.index}>
              <TableCell className="font-mono text-[12px] text-muted-foreground">
                {step.index}
              </TableCell>
              <TableCell className="max-w-56">
                <p className="text-[12.5px] font-medium">{step.action}</p>
                {step.target && (
                  <p className="truncate font-mono text-[11px] text-muted-foreground">
                    {step.target}
                  </p>
                )}
                {step.value_length !== null && (
                  <p className="text-[11px] text-muted-foreground">
                    {step.value_length} characters typed
                  </p>
                )}
              </TableCell>
              <TableCell className="hidden max-w-56 md:table-cell">
                {observation ? (
                  <>
                    <p className="truncate text-[12.5px]">{observation.dom.title || 'Untitled'}</p>
                    <p className="font-mono text-[11px] text-muted-foreground">
                      HTTP {observation.status ?? '—'}
                    </p>
                  </>
                ) : (
                  <span className="text-[12px] text-muted-foreground">No page</span>
                )}
              </TableCell>
              <TableCell className="max-w-64">
                <StepReport step={step} />
              </TableCell>
            </TableRow>
          )
        })}
      </TableBody>
    </Table>
  )
}

function StepReport({ step }: { step: SessionStep }) {
  const observation = step.observation
  const status = observation?.status ?? null
  const consoleErrors = observation?.console_errors ?? []
  const failedRequests = observation?.failed_requests ?? []
  const pageFailed = status !== null && status >= 500
  const isClean =
    !step.error && !pageFailed && consoleErrors.length === 0 && failedRequests.length === 0

  if (isClean) return <span className="text-[12px] text-muted-foreground">No error reported</span>

  return (
    <div className="flex flex-col gap-0.5 text-[11.5px]">
      {step.error && <p className="line-clamp-2 text-rose-300">{step.error}</p>}
      {pageFailed && <p className="text-rose-300">Page answered HTTP {status}</p>}
      {consoleErrors.slice(0, 1).map((entry) => (
        <p key={entry.text} className="line-clamp-2 text-rose-300/90" title={entry.text}>
          {entry.source}: {entry.text}
        </p>
      ))}
      {failedRequests.slice(0, 1).map((request) => (
        <p
          key={`${request.method}-${request.url}-${request.status ?? request.failure}`}
          className="line-clamp-2 text-amber-300/90"
          title={`${request.method} ${request.url}`}
        >
          {request.method} {request.url} — {request.failure ?? `HTTP ${request.status}`}
        </p>
      ))}
      {(consoleErrors.length > 1 || failedRequests.length > 1) && (
        <p className="text-muted-foreground">
          {consoleErrors.length} console error{consoleErrors.length === 1 ? '' : 's'} ·{' '}
          {failedRequests.length} failed request{failedRequests.length === 1 ? '' : 's'}
        </p>
      )}
    </div>
  )
}

function LoadingReport() {
  return (
    <Card>
      <CardContent className="flex flex-col gap-3 px-5 py-6">
        <Skeleton className="h-5 w-1/4" />
        <Skeleton className="h-10 w-full" />
        <Skeleton className="h-4 w-2/3" />
      </CardContent>
    </Card>
  )
}

function NoSessions() {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <FileText className="size-4 text-muted-foreground" />
          Nothing to report yet
        </CardTitle>
        <CardDescription>
          A report is built from a session's stored plan, verdicts and steps.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <p className="text-[13px] text-muted-foreground">
          Create a session first, then ask for a plan and run it. Its results appear here.
        </p>
      </CardContent>
    </Card>
  )
}
