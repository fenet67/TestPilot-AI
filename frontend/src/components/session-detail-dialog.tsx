import { ArrowUpRight } from 'lucide-react'
import type { ReactNode } from 'react'

import { StatusBadge } from '@/components/status-badge'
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
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-1 border-b border-border py-2.5 last:border-0">
      <dt className="text-[11px] tracking-[0.06em] text-muted-foreground uppercase">{label}</dt>
      <dd className="text-[13px] break-words">{children}</dd>
    </div>
  )
}

export function SessionDetailDialog({ session, onOpenChange }: SessionDetailDialogProps) {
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

            <p className="mt-3 text-[11px] leading-relaxed text-muted-foreground">
              Steps, evidence and verdicts appear here once the agent loop is wired up on Day 12.
            </p>
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}
