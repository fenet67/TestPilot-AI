import { Activity, AlertTriangle, CheckCircle2, FlaskConical, RefreshCw, TriangleAlert } from 'lucide-react'

import { StatCard } from '@/components/stat-card'
import { PlanStatusBadge, StatusBadge } from '@/components/status-badge'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Skeleton } from '@/components/ui/skeleton'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { useEvaluation } from '@/hooks/use-evaluation'
import type { EvaluationCheck, EvaluationCheckStatus, SessionEvaluation } from '@/lib/api'
import { formatRelativeTime, splitTarget } from '@/lib/format'

const CHECK_BADGE: Record<
  EvaluationCheckStatus,
  { label: string; variant: 'success' | 'danger' | 'default' }
> = {
  passed: { label: 'Passed', variant: 'success' },
  failed: { label: 'Failed', variant: 'danger' },
  not_applicable: { label: 'Not applicable', variant: 'default' },
}

function formatRate(rate: number | null): string {
  if (rate === null) return '—'
  return `${Math.round(rate * 100)}%`
}

/**
 * The evaluation screen: outcome totals and four consistency checks over every
 * session's latest stored plan. It reads only stored rows — no model call, no page.
 */
export function EvaluationScreen() {
  const { state, reload } = useEvaluation()

  if (state.status === 'loading') return <EvaluationSkeleton />
  if (state.status === 'error') return <EvaluationError error={state.error} onReload={reload} />

  const { totals, checks, sessions } = state.summary
  const applicable = checks.filter((check) => check.status !== 'not_applicable')
  const passedChecks = checks.filter((check) => check.status === 'passed').length
  const decided = totals.passed + totals.failed

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-[12px] text-muted-foreground">
          Computed {formatRelativeTime(state.summary.generated_at)} from stored rows only.
        </p>
        <Button variant="outline" size="sm" onClick={reload}>
          <RefreshCw />
          Reload
        </Button>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard
          label="Evaluated plans"
          value={totals.evaluated_plans}
          hint={`of ${totals.planned_sessions} planned session${totals.planned_sessions === 1 ? '' : 's'}`}
          icon={FlaskConical}
          tone="primary"
        />
        <StatCard
          label="Cases decided"
          value={decided}
          hint={`${totals.passed} passed · ${totals.failed} failed`}
          icon={CheckCircle2}
          tone="success"
        />
        <StatCard
          label="Pass rate"
          value={
            totals.pass_rate === null ? '—' : `${Math.round(totals.pass_rate * 100)}%`
          }
          hint={totals.pass_rate === null ? 'no case decided yet' : 'passed of passed + failed'}
          icon={Activity}
          tone="warning"
        />
        <StatCard
          label="Checks passed"
          value={passedChecks}
          hint={
            applicable.length === 0
              ? `of ${checks.length}; nothing to check yet`
              : `of ${applicable.length} applicable`
          }
          icon={TriangleAlert}
          tone={checks.some((check) => check.status === 'failed') ? 'danger' : 'primary'}
        />
      </div>

      <Card>
        <CardHeader className="pb-3">
          <CardTitle>Consistency checks</CardTitle>
          <CardDescription>
            Four rules checked by code over the stored verdicts, steps, analyses and bug reports.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          {checks.map((check) => (
            <CheckBlock key={check.id} check={check} />
          ))}
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="pb-3">
          <CardTitle>Outcomes</CardTitle>
          <CardDescription>
            {totals.cases} case{totals.cases === 1 ? '' : 's'} across the latest plan of each
            session: {totals.passed} passed, {totals.failed} failed, {totals.skipped} skipped,{' '}
            {totals.pending} pending.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <dl className="grid gap-x-6 gap-y-3 sm:grid-cols-2 lg:grid-cols-4">
            <Outcome label="Application bugs" value={totals.application_bugs} />
            <Outcome label="Test assumptions" value={totals.test_assumptions} />
            <Outcome label="Automation errors" value={totals.automation_errors} />
            <Outcome label="Unanalysed failures" value={totals.unanalysed_failures} />
            <Outcome label="Bug reports" value={totals.bug_reports} />
            <Outcome label="Recorded steps" value={totals.steps} />
            <Outcome label="Grounded plans" value={totals.grounded_plans} />
            <Outcome label="Sessions" value={totals.sessions} />
          </dl>
        </CardContent>
      </Card>

      {sessions.length === 0 ? (
        <Card>
          <CardHeader>
            <CardTitle>No stored results yet</CardTitle>
            <CardDescription>
              The evaluation reads stored plans, verdicts, steps and bug reports.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <p className="text-[13px] text-muted-foreground">
              Create a session, ask for a plan, run it and evaluate its cases. Its results appear
              here.
            </p>
          </CardContent>
        </Card>
      ) : (
        <Card>
          <CardHeader className="pb-3">
            <CardTitle>Sessions</CardTitle>
            <CardDescription>
              One row per session, newest first, counting its latest plan version only.
            </CardDescription>
          </CardHeader>
          <CardContent className="p-0">
            <SessionRows rows={sessions} />
          </CardContent>
        </Card>
      )}
    </div>
  )
}

function CheckBlock({ check }: { check: EvaluationCheck }) {
  const badge = CHECK_BADGE[check.status]

  return (
    <div className="rounded-lg border border-border bg-background/40 p-3.5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="flex min-w-0 items-center gap-2 text-[13px] font-medium">
          {check.status === 'passed' ? (
            <CheckCircle2 className="size-4 shrink-0 text-emerald-300" />
          ) : check.status === 'failed' ? (
            <AlertTriangle className="size-4 shrink-0 text-rose-300" />
          ) : (
            <span aria-hidden="true" className="size-4 shrink-0" />
          )}
          <span className="break-words">{check.title}</span>
        </p>
        <Badge variant={badge.variant}>{badge.label}</Badge>
      </div>
      <p className="mt-2 text-[12.5px] text-muted-foreground">{check.detail}</p>
      <p className="mt-1 font-mono text-[11px] text-muted-foreground">
        {check.checked} checked · {check.failures} failure{check.failures === 1 ? '' : 's'}
      </p>
    </div>
  )
}

function Outcome({ label, value }: { label: string; value: number }) {
  return (
    <div className="flex flex-col gap-1">
      <dt className="text-[10px] tracking-[0.08em] text-muted-foreground uppercase">{label}</dt>
      <dd className="text-[15px] font-semibold tabular-nums">{value}</dd>
    </div>
  )
}

function SessionRows({ rows }: { rows: SessionEvaluation[] }) {
  return (
    <Table>
      <TableHeader className="bg-primary/[0.05]">
        <TableRow className="hover:bg-transparent">
          <TableHead>Target</TableHead>
          <TableHead>Session</TableHead>
          <TableHead>Latest plan</TableHead>
          <TableHead>Verdicts</TableHead>
          <TableHead>Pass rate</TableHead>
          <TableHead>Checks</TableHead>
          <TableHead className="hidden lg:table-cell">Steps</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((row) => {
          const target = splitTarget(row.url)
          return (
            <TableRow key={row.session_id}>
              <TableCell className="max-w-56">
                <p className="truncate text-[12.5px] font-medium">{target.host}</p>
                <p className="line-clamp-1 text-[11.5px] text-muted-foreground">{row.objective}</p>
              </TableCell>
              <TableCell>
                <StatusBadge status={row.session_status} />
              </TableCell>
              <TableCell>
                {row.plan_version === null || row.plan_status === null ? (
                  <span className="text-[12px] text-muted-foreground">Not planned</span>
                ) : (
                  <span className="flex flex-wrap items-center gap-1.5">
                    <span className="font-mono text-[11.5px] text-muted-foreground">
                      v{row.plan_version}
                    </span>
                    <PlanStatusBadge status={row.plan_status} />
                    {row.knowledge_notes > 0 && (
                      <span className="text-[11px] text-muted-foreground">
                        {row.knowledge_notes} note{row.knowledge_notes === 1 ? '' : 's'}
                      </span>
                    )}
                  </span>
                )}
              </TableCell>
              <TableCell className="text-[12px] text-muted-foreground">
                {row.cases === 0 ? (
                  '—'
                ) : (
                  <>
                    <span className="text-emerald-300">{row.passed} passed</span> ·{' '}
                    <span className="text-rose-300">{row.failed} failed</span> ·{' '}
                    {row.skipped} skipped
                    {row.pending > 0 ? ` · ${row.pending} pending` : ''}
                  </>
                )}
              </TableCell>
              <TableCell className="text-[12.5px] font-medium tabular-nums">
                {formatRate(row.pass_rate)}
              </TableCell>
              <TableCell>
                {row.check_failures === 0 ? (
                  <Badge variant="success">Clean</Badge>
                ) : (
                  <Badge variant="danger">
                    {row.check_failures} failure{row.check_failures === 1 ? '' : 's'}
                  </Badge>
                )}
              </TableCell>
              <TableCell className="hidden text-[12px] tabular-nums lg:table-cell">
                {row.steps}
              </TableCell>
            </TableRow>
          )
        })}
      </TableBody>
    </Table>
  )
}

function EvaluationSkeleton() {
  return (
    <div className="flex flex-col gap-4">
      <Skeleton className="h-24 w-full" />
      <Skeleton className="h-48 w-full" />
      <Skeleton className="h-32 w-full" />
    </div>
  )
}

function EvaluationError({ error, onReload }: { error: string; onReload: () => void }) {
  return (
    <Card>
      <CardContent className="flex flex-col items-start gap-3 px-5 py-10">
        <p className="flex items-center gap-2 text-sm font-medium">
          <AlertTriangle className="size-4 text-rose-300" />
          The evaluation could not be loaded
        </p>
        <p className="max-w-prose text-[13px] text-muted-foreground">{error}</p>
        <Button variant="outline" size="sm" onClick={onReload}>
          <RefreshCw />
          Try again
        </Button>
      </CardContent>
    </Card>
  )
}
