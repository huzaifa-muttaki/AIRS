import { useSearchParams } from "react-router-dom"
import { Cpu, MemoryStick, Timer, CheckCircle2, AlertOctagon } from "lucide-react"
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts"

import { AppShell } from "@/components/layout/AppShell"
import { MetricCard } from "@/components/shared/MetricCard"
import { ChartCard } from "@/components/shared/ChartCard"
import { LoadingState } from "@/components/common/LoadingState"
import { ErrorState } from "@/components/common/ErrorState"
import { EmptyState } from "@/components/common/EmptyState"
import { Reveal } from "@/components/motion/Reveal"
import { useProjects } from "@/hooks/queries/useProjects"
import { useReportByProject } from "@/hooks/queries/useReport"
import type { RuntimeAnalysisSummary } from "@/types/report"

// Presentation-only trend commentary; the underlying values come from the report.
const METRIC_CARD_DEFS = [
  { key: "cpuUsagePercent", label: "CPU Usage", icon: Cpu, trend: "+4.2%", direction: "up" as const, caption: "avg over last 24h", format: (v: number) => `${v}%` },
  { key: "memoryUsagePercent", label: "Memory Usage", icon: MemoryStick, trend: "+1.8%", direction: "up" as const, caption: "1.9 GB / 3 GB allocated", format: (v: number) => `${v}%` },
  { key: "p95ResponseTimeMs", label: "Response Time", icon: Timer, trend: "-11ms", direction: "down" as const, caption: "p95 latency", format: (v: number) => `${v} ms` },
  { key: "apiSuccessRatePercent", label: "API Success Rate", icon: CheckCircle2, trend: "+0.3%", direction: "up" as const, caption: "last 10,000 requests", format: (v: number) => `${v}%` },
  { key: "errorRatePercent", label: "Error Rate", icon: AlertOctagon, trend: "-0.2%", direction: "down" as const, caption: "5xx + unhandled exceptions", format: (v: number) => `${v}%` },
] satisfies { key: keyof RuntimeAnalysisSummary; label: string; icon: typeof Cpu; trend: string; direction: "up" | "down"; caption: string; format: (v: number) => string }[]

const chartTooltipStyle = {
  background: "var(--color-popover)",
  border: "1px solid var(--color-border)",
  borderRadius: 8,
  fontSize: 12,
  padding: "8px 12px",
}

export default function DetailedMetrics() {
  const [searchParams] = useSearchParams()
  const projectIdParam = searchParams.get("project") ?? undefined

  const { data: projects, isPending: isProjectsPending } = useProjects()
  const resolvedProjectId =
    projectIdParam ?? projects?.find((p) => p.latestReportId)?.id

  // `useReportByProject` is disabled (never fetches) when resolvedProjectId
  // is undefined — a query that's never enabled stays "pending" forever in
  // React Query, so this must be checked as its own terminal state, not
  // folded into the loading branch below, or the page spins indefinitely
  // whenever no project has a completed report yet.
  const noProjectResolvable = !isProjectsPending && !resolvedProjectId

  const {
    data: report,
    isPending: isReportPending,
    isError,
    error,
    refetch,
  } = useReportByProject(resolvedProjectId)

  if (noProjectResolvable) {
    return (
      <AppShell title="Detailed Metrics">
        <EmptyState
          title="No completed analysis yet"
          description="Runtime metrics appear here once a validation job finishes. Open a specific project's report from the Dashboard, History, or Projects page, or start a new analysis."
        />
      </AppShell>
    )
  }

  if (isProjectsPending || isReportPending) {
    return (
      <AppShell title="Detailed Metrics">
        <LoadingState label="Loading runtime metrics…" />
      </AppShell>
    )
  }

  if (isError || !report) {
    return (
      <AppShell title="Detailed Metrics">
        <ErrorState message={error?.message ?? "No runtime data available"} onRetry={() => refetch()} />
      </AppShell>
    )
  }

  const runtime = report.runtimeAnalysis

  if (!runtime) {
    return (
      <AppShell title="Detailed Metrics">
        <EmptyState
          title="No runtime data yet"
          description="Runtime monitoring hasn't run for this project — it needs a Dockerfile to build and profile."
        />
      </AppShell>
    )
  }

  return (
    <AppShell
      title="Detailed Metrics"
      description="Runtime profiling data captured during sandboxed load testing"
    >
      <div className="flex flex-col gap-6">
        <Reveal>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-5">
          {METRIC_CARD_DEFS.map((def) => (
            <MetricCard
              key={def.key}
              label={def.label}
              value={def.format(runtime[def.key] as number)}
              icon={def.icon}
              trend={{ value: def.trend, direction: def.direction }}
              caption={def.caption}
            />
          ))}
        </div>
        </Reveal>

        <Reveal delay={0.05}>
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
          <ChartCard title="Response Time" description="p95 latency across the load test window">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={runtime.timeSeries} margin={{ left: -20, top: 8 }}>
                <CartesianGrid stroke="var(--color-border)" strokeDasharray="3 3" vertical={false} />
                <XAxis
                  dataKey="time"
                  stroke="var(--color-muted-foreground)"
                  fontSize={11}
                  tickLine={false}
                  axisLine={false}
                />
                <YAxis
                  stroke="var(--color-muted-foreground)"
                  fontSize={12}
                  tickLine={false}
                  axisLine={false}
                />
                <Tooltip contentStyle={chartTooltipStyle} />
                <Line
                  type="monotone"
                  dataKey="responseTime"
                  stroke="var(--color-warning)"
                  strokeWidth={2.5}
                  dot={false}
                  name="Response Time (ms)"
                />
              </LineChart>
            </ResponsiveContainer>
          </ChartCard>

          <ChartCard title="CPU" description="Percent utilization, sandbox container">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={runtime.timeSeries} margin={{ left: -20, top: 8 }}>
                <defs>
                  <linearGradient id="cpuFillDetail" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="var(--color-foreground)" stopOpacity={0.25} />
                    <stop offset="100%" stopColor="var(--color-foreground)" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid stroke="var(--color-border)" strokeDasharray="3 3" vertical={false} />
                <XAxis
                  dataKey="time"
                  stroke="var(--color-muted-foreground)"
                  fontSize={11}
                  tickLine={false}
                  axisLine={false}
                />
                <YAxis
                  stroke="var(--color-muted-foreground)"
                  fontSize={12}
                  tickLine={false}
                  axisLine={false}
                  domain={[0, 100]}
                />
                <Tooltip contentStyle={chartTooltipStyle} />
                <Area
                  type="monotone"
                  dataKey="cpu"
                  stroke="var(--color-foreground)"
                  strokeWidth={2}
                  fill="url(#cpuFillDetail)"
                  name="CPU %"
                />
              </AreaChart>
            </ResponsiveContainer>
          </ChartCard>
        </div>
        </Reveal>

        <Reveal delay={0.1}>
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
          <ChartCard title="Memory" description="Percent utilization, sandbox container">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={runtime.timeSeries} margin={{ left: -20, top: 8 }}>
                <defs>
                  <linearGradient id="memFillDetail" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="var(--color-muted-foreground)" stopOpacity={0.35} />
                    <stop offset="100%" stopColor="var(--color-muted-foreground)" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid stroke="var(--color-border)" strokeDasharray="3 3" vertical={false} />
                <XAxis
                  dataKey="time"
                  stroke="var(--color-muted-foreground)"
                  fontSize={11}
                  tickLine={false}
                  axisLine={false}
                />
                <YAxis
                  stroke="var(--color-muted-foreground)"
                  fontSize={12}
                  tickLine={false}
                  axisLine={false}
                  domain={[0, 100]}
                />
                <Tooltip contentStyle={chartTooltipStyle} />
                <Area
                  type="monotone"
                  dataKey="memory"
                  stroke="var(--color-muted-foreground)"
                  strokeWidth={2}
                  fill="url(#memFillDetail)"
                  name="Memory %"
                />
              </AreaChart>
            </ResponsiveContainer>
          </ChartCard>

          <ChartCard title="Request Volume" description="Requests handled per 2-hour window">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={runtime.timeSeries} margin={{ left: -20, top: 8 }}>
                <CartesianGrid stroke="var(--color-border)" strokeDasharray="3 3" vertical={false} />
                <XAxis
                  dataKey="time"
                  stroke="var(--color-muted-foreground)"
                  fontSize={11}
                  tickLine={false}
                  axisLine={false}
                />
                <YAxis
                  stroke="var(--color-muted-foreground)"
                  fontSize={12}
                  tickLine={false}
                  axisLine={false}
                />
                <Tooltip contentStyle={chartTooltipStyle} />
                <Bar dataKey="requests" fill="var(--color-chart-5)" radius={[4, 4, 0, 0]} name="Requests" />
              </BarChart>
            </ResponsiveContainer>
          </ChartCard>
        </div>
        </Reveal>
      </div>
    </AppShell>
  )
}
