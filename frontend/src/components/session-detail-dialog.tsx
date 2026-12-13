import { ArrowUpRight, FileText } from 'lucide-react'
import type { ReactNode } from 'react'

import { StatusBadge } from '@/components/status-badge'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import type { Session } from '@/lib/api'
import { formatAbsoluteTime, formatLimits, formatRelativeTime } from '@/lib/format'

type SessionDetailDialogProps = {
  session: Session | null
  onOpenChange: (open: boolean) => void
  onOpenReport: (session: Session) => void
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-1 border-b border-border py-2.5 last:border-0">
      <dt className="text-[11px] tracking-[0.06em] text-muted-foreground uppercase">{label}</dt>
      <dd className="text-[13px] break-words">{children}</dd>
    </div>
  )
}

export function SessionDetailDialog({
  session,
  onOpenChange,
  onOpenReport,
}: SessionDetailDialogProps) {
  return (
    <Dialog open={session !== null} onOpenChange={onOpenChange}>
      <DialogContent>
        {session && (
          <>
            <DialogHeader>
              <DialogTitle className="flex flex-wrap items-center gap-2">
                Session
                <StatusBadge status={session.status} />
              </DialogTitle>
              <DialogDescription>
                Created {formatRelativeTime(session.created_at)} ·{' '}
                {formatAbsoluteTime(session.created_at)}
              </DialogDescription>
            </DialogHeader>

            <dl className="mt-3">
              <Field label="Target">
                <a
                  href={session.url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 font-mono text-[12px] text-primary hover:underline"
                >
                  {session.url}
                  <ArrowUpRight className="size-3" />
                </a>
              </Field>
              <Field label="Objective">{session.objective}</Field>
              <Field label="Limits">
                {formatLimits(session.limits.max_steps, session.limits.max_duration_seconds)}
              </Field>
              <Field label="Last update">
                {formatRelativeTime(session.updated_at)} · {formatAbsoluteTime(session.updated_at)}
              </Field>
              <Field label="Session id">
                <span className="font-mono text-[11px] text-muted-foreground">{session.id}</span>
              </Field>
            </dl>

            <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3">
              <p className="text-[11px] text-muted-foreground">
                Plan, verdicts and recorded steps are on the Reports screen.
              </p>
              <Button variant="outline" size="sm" onClick={() => onOpenReport(session)}>
                <FileText />
                Open report
              </Button>
            </div>
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}
