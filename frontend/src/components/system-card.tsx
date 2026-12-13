import { ServerCog } from 'lucide-react'
import type { ReactNode } from 'react'

import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import type { HealthState } from '@/hooks/use-health'
import { API_BASE_URL } from '@/lib/api'
import { formatAbsoluteTime } from '@/lib/format'

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-3 py-1.5">
      <dt className="text-[12px] text-muted-foreground">{label}</dt>
      <dd className="truncate text-right text-[12px]">{children}</dd>
    </div>
  )
}

/** Read-only view of the backend this dashboard is bound to. */
export function SystemCard({ health }: { health: HealthState }) {
  return (
    <Card>
      <CardHeader className="flex-row items-center gap-2 pb-2">
        <ServerCog className="size-4 text-muted-foreground" />
        <CardTitle>Backend</CardTitle>
      </CardHeader>
      <CardContent>
        <dl className="divide-y divide-border">
          <Row label="Endpoint">
            <span className="font-mono text-[11px]">{API_BASE_URL}</span>
          </Row>

          {health.state === 'online' ? (
            <>
              <Row label="Service">{health.health.service}</Row>
              <Row label="Version">{health.health.version}</Row>
              <Row label="Environment">{health.health.environment}</Row>
              <Row label="Last check">{formatAbsoluteTime(health.checkedAt.toISOString())}</Row>
            </>
          ) : health.state === 'offline' ? (
            <Row label="Status">
              <span className="text-rose-300">Unreachable</span>
            </Row>
          ) : (
            <Row label="Status">Checking…</Row>
          )}
        </dl>

        <p className="mt-3 border-t border-border pt-3 text-[11px] leading-relaxed text-muted-foreground">
          Sessions, plans and steps are stored in PostgreSQL. A live browser page is held by the
          backend process for the length of a run.
        </p>
      </CardContent>
    </Card>
  )
}
