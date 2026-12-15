import { BarChart3, PieChart as PieChartIcon, Timer } from 'lucide-react'
import type { ComponentType, ReactNode } from 'react'
import { useMemo } from 'react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import type { PlannedCase, Session, SessionStep } from '@/lib/api'
import {
  caseVerdicts,
  sessionsByDay,
  sessionsByStatus,
  stepDurations,
} from '@/lib/chart-data'

const TOOLTIP_STYLE = {
  background: 'var(--card)',
  border: '1px solid var(--border)',
  borderRadius: 8,
  fontSize: 12,
  color: 'var(--foreground)',
}

const TOOLTIP_LABEL_STYLE = { color: 'var(--foreground)', fontWeight: 600 }
const TOOLTIP_ITEM_STYLE = { color: 'var(--muted-foreground)' }
const AXIS_TICK = { fill: 'var(--muted-foreground)', fontSize: 11 }
const CURSOR = { fill: 'var(--muted)', opacity: 0.35 }

function formatMs(value: number): string {
  return value >= 1000 ? `${(value / 1000).toFixed(1)} s` : `${value} ms`
}

/** Two charts that summarise the session list: created per day and status mix. */
export function SessionsCharts({ sessions }: { sessions: Session[] }) {
  const days = useMemo(() => sessionsByDay(sessions), [sessions])
  const statuses = useMemo(() => sessionsByStatus(sessions), [sessions])

  if (sessions.length === 0) return null

  const inWindow = days.reduce((total, point) => total + point.count, 0)

  return (
    <div className="grid items-stretch gap-4 lg:grid-cols-2">
      <ChartCard
        icon={BarChart3}
        title="Sessions created"
        description={
          inWindow === 0
            ? 'No session was created in the last 7 days.'
            : `${inWindow} session${inWindow === 1 ? '' : 's'} created in the last 7 days, by local day.`
        }
      >
        <ResponsiveContainer width="100%" height={200}>
          <BarChart data={days} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}>
            <CartesianGrid vertical={false} stroke="var(--border)" strokeDasharray="3 3" />
            <XAxis
              dataKey="label"
              tick={AXIS_TICK}
              tickLine={false}
              axisLine={false}
              interval="preserveStartEnd"
            />
            <YAxis
              allowDecimals={false}
              tick={AXIS_TICK}
              tickLine={false}
              axisLine={false}
              width={36}
            />
            <Tooltip
              contentStyle={TOOLTIP_STYLE}
              labelStyle={TOOLTIP_LABEL_STYLE}
              itemStyle={TOOLTIP_ITEM_STYLE}
              cursor={CURSOR}
            />
            <Bar
              dataKey="count"
              name="Sessions"
              fill="var(--primary)"
              radius={[4, 4, 0, 0]}
              maxBarSize={36}
              isAnimationActive={false}
            />
          </BarChart>
        </ResponsiveContainer>
      </ChartCard>

      <ChartCard
        icon={BarChart3}
        title="Sessions by status"
        description={`${sessions.length} stored session${sessions.length === 1 ? '' : 's'}, counted by the status the server returned.`}
      >
        <ResponsiveContainer width="100%" height={200}>
          <BarChart
            data={statuses}
            layout="vertical"
            margin={{ top: 4, right: 16, left: 4, bottom: 0 }}
          >
            <CartesianGrid horizontal={false} stroke="var(--border)" strokeDasharray="3 3" />
            <XAxis
              type="number"
              allowDecimals={false}
              tick={AXIS_TICK}
              tickLine={false}
              axisLine={false}
            />
            <YAxis
              type="category"
              dataKey="label"
              width={76}
              tick={AXIS_TICK}
              tickLine={false}
              axisLine={false}
            />
            <Tooltip
              contentStyle={TOOLTIP_STYLE}
              labelStyle={TOOLTIP_LABEL_STYLE}
              itemStyle={TOOLTIP_ITEM_STYLE}
              cursor={CURSOR}
            />
            <Bar
              dataKey="count"
              name="Sessions"
              radius={[0, 4, 4, 0]}
              maxBarSize={22}
              isAnimationActive={false}
            >
              {statuses.map((point) => (
                <Cell key={point.status} fill={point.color} />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </ChartCard>
    </div>
  )
}

/** Two charts for one stored report: case verdicts and recorded step durations. */
export function ReportCharts({ cases, steps }: { cases: PlannedCase[]; steps: SessionStep[] }) {
  const verdicts = useMemo(() => caseVerdicts(cases), [cases])
  const durations = useMemo(() => stepDurations(steps), [steps])
  const total = cases.length

  return (
    <div className="grid items-stretch gap-4 lg:grid-cols-2">
      <ChartCard
        icon={PieChartIcon}
        title="Case verdicts"
        description={`${total} stored case${total === 1 ? '' : 's'} in this plan, counted by verdict.`}
      >
        <div className="flex flex-col items-center gap-3 sm:flex-row sm:justify-center">
          <div className="h-[190px] w-full min-w-0 sm:max-w-[220px]">
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie
                  data={verdicts}
                  dataKey="count"
                  nameKey="label"
                  innerRadius={48}
                  outerRadius={74}
                  paddingAngle={2}
                  stroke="none"
                  isAnimationActive={false}
                >
                  {verdicts.map((point) => (
                    <Cell key={point.status} fill={point.color} />
                  ))}
                </Pie>
                <Tooltip
                  contentStyle={TOOLTIP_STYLE}
                  labelStyle={TOOLTIP_LABEL_STYLE}
                  itemStyle={TOOLTIP_ITEM_STYLE}
                />
              </PieChart>
            </ResponsiveContainer>
          </div>
          <ul className="flex shrink-0 flex-col gap-1.5 text-[12px]">
            {verdicts.map((point) => (
              <li key={point.status} className="flex items-center gap-2">
                <span
                  aria-hidden="true"
                  className="size-2.5 rounded-full"
                  style={{ background: point.color }}
                />
                <span className="min-w-16 text-muted-foreground">{point.label}</span>
                <span className="font-medium tabular-nums">{point.count}</span>
              </li>
            ))}
          </ul>
        </div>
      </ChartCard>

      <ChartCard
        icon={Timer}
        title="Step duration"
        description={
          durations.length === 0
            ? 'No step was recorded for this session.'
            : `Browser-reported duration of each of the ${durations.length} recorded step${durations.length === 1 ? '' : 's'}.`
        }
      >
        {durations.length === 0 ? (
          <p className="flex h-[190px] items-center text-[13px] text-muted-foreground">
            Run the session to record steps; their durations appear here.
          </p>
        ) : (
          <ResponsiveContainer width="100%" height={200}>
            <BarChart data={durations} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
              <CartesianGrid vertical={false} stroke="var(--border)" strokeDasharray="3 3" />
              <XAxis
                dataKey="index"
                tick={AXIS_TICK}
                tickLine={false}
                axisLine={false}
                tickFormatter={(value) => `#${value}`}
              />
              <YAxis
                tick={AXIS_TICK}
                tickLine={false}
                axisLine={false}
                width={48}
                tickFormatter={(value: number) => formatMs(value)}
              />
              <Tooltip
                contentStyle={TOOLTIP_STYLE}
                labelStyle={TOOLTIP_LABEL_STYLE}
                itemStyle={TOOLTIP_ITEM_STYLE}
                cursor={CURSOR}
                labelFormatter={(value) => `Step ${value}`}
              />
              <Bar
                dataKey="duration_ms"
                name="Duration"
                unit=" ms"
                fill="var(--chart-5)"
                radius={[4, 4, 0, 0]}
                maxBarSize={36}
                isAnimationActive={false}
              />
            </BarChart>
          </ResponsiveContainer>
        )}
      </ChartCard>
    </div>
  )
}

function ChartCard({
  icon: Icon,
  title,
  description,
  children,
}: {
  icon: ComponentType<{ className?: string }>
  title: string
  description: string
  children: ReactNode
}) {
  return (
    <Card className="min-w-0">
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2">
          <Icon className="size-4 text-primary" />
          {title}
        </CardTitle>
        <CardDescription>{description}</CardDescription>
      </CardHeader>
      <CardContent className="min-w-0">{children}</CardContent>
    </Card>
  )
}
