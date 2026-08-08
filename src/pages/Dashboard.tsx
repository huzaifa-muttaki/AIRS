import { CloudCog, Plus } from "lucide-react"
import {
  Area,
  AreaChart,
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
import { ProjectTable } from "@/components/shared/ProjectTable"
import { LoadingState } from "@/components/common/LoadingState"
import { ErrorState } from "@/components/common/ErrorState"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { useDashboardSummary } from "@/hooks/queries/useDashboardSummary"
import { SIGNAL_DEFINITIONS } from "@/config/signals"

const chartTooltipStyle = {
  background: "var(--color-popover)",
  border: "1px solid var(--color-border)",
  borderRadius: 8,
  fontSize: 12,
  padding: "8px 12px",
}

// Order/subset the Dashboard renders today. Every other signal in
// SIGNAL_DEFINITIONS (dependencyHealth, technicalDebtScore, etc.) is
// already modeled and ready for a future tile — see src/config/signals.ts.
const VISIBLE_SIGNALS = ["securityScore", "runtimeStability", "architectureHealth", "maintainability"] as const

export default function Dashboard() {
  const { data: summary, isPending, isError, error, refetch } = useDashboardSummary()

  return (
    <AppShell
      title="Dashboard"
      description="Overview of production readiness across all tracked projects"
      action={
        <Button size="sm" className="hidden sm:inline-flex">
          <Plus /> New Analysis
        </Button>
      }
    >
      {isPending ? (
        <LoadingState label="Loading dashboard…" />
      ) : isError ? (
        <ErrorState message={error.message} onRetry={() => refetch()} />
      ) : (
        <div className="flex flex-col gap-6">
          {/* Top metric cards */}
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
            <MetricCard
              label={SIGNAL_DEFINITIONS.deploymentConfidence.label}
              value={SIGNAL_DEFINITIONS.deploymentConfidence.format(summary.signals)}
              icon={SIGNAL_DEFINITIONS.deploymentConfidence.icon}
              tone={SIGNAL_DEFINITIONS.deploymentConfidence.tone}
              ringValue={summary.signals.deploymentConfidence}
              caption={summary.signals.validationStatus}
              className="xl:col-span-2"
            />
            {VISIBLE_SIGNALS.map((key) => {
              const def = SIGNAL_DEFINITIONS[key]
              const delta = summary.scoreDeltas[key]
              return (
                <MetricCard
                  key={key}
                  label={def.label}
                  value={def.format(summary.signals)}
                  icon={def.icon}
                  tone={def.tone}
                  trend={
                    delta !== undefined
                      ? { value: `${delta > 0 ? "+" : ""}${delta}%`, direction: delta > 0 ? "up" : delta < 0 ? "down" : "neutral" }
                      : undefined
                  }
                  caption="vs last scan"
                />
              )
            })}
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <Card className="p-5 sm:col-span-2 xl:col-span-1">
              <div className="flex items-start justify-between">
                <div className="flex flex-col gap-1">
                  <span className="text-xs font-medium text-muted-foreground">
                    Cloud Cost Risk
                  </span>
                  <span className="text-2xl font-semibold tracking-tight text-warning">
                    {summary.cloudCostRisk}
                  </span>
                </div>
                <div className="flex size-9 items-center justify-center rounded-lg bg-warning/12 text-warning">
                  <CloudCog className="size-4.5" />
                </div>
              </div>
              <p className="mt-3 text-xs text-muted-foreground">{summary.cloudCostNote}</p>
            </Card>
          </div>

          {/* Charts */}
          <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
            <ChartCard
              title="Production Readiness Trend"
              description="6-month rolling average across all projects"
              className="xl:col-span-2"
            >
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={summary.readinessTrend} margin={{ left: -20, top: 8 }}>
                  <defs>
                    <linearGradient id="readinessFill" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor="var(--color-primary)" stopOpacity={0.35} />
                      <stop offset="100%" stopColor="var(--color-primary)" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid stroke="var(--color-border)" strokeDasharray="3 3" vertical={false} />
                  <XAxis
                    dataKey="date"
                    stroke="var(--color-muted-foreground)"
                    fontSize={12}
                    tickLine={false}
                    axisLine={false}
                  />
                  <YAxis
                    stroke="var(--color-muted-foreground)"
                    fontSize={12}
                    tickLine={false}
                    axisLine={false}
                    domain={[40, 100]}
                  />
                  <Tooltip contentStyle={chartTooltipStyle} />
                  <Area
                    type="monotone"
                    dataKey="readiness"
                    stroke="var(--color-primary)"
                    strokeWidth={2.5}
                    fill="url(#readinessFill)"
                    name="Readiness"
                  />
                </AreaChart>
              </ResponsiveContainer>
            </ChartCard>

            <ChartCard title="CPU Usage" description="Sandbox average, last 24h">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={summary.systemTimeSeries} margin={{ left: -20, top: 8 }}>
                  <defs>
                    <linearGradient id="cpuFill" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor="var(--color-accent)" stopOpacity={0.4} />
                      <stop offset="100%" stopColor="var(--color-accent)" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid stroke="var(--color-border)" strokeDasharray="3 3" vertical={false} />
                  <XAxis dataKey="time" hide />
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
                    stroke="var(--color-accent)"
                    strokeWidth={2}
                    fill="url(#cpuFill)"
                    name="CPU %"
                  />
                </AreaChart>
              </ResponsiveContainer>
            </ChartCard>
          </div>

          <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
            <ChartCard title="Memory Usage" description="Sandbox average, last 24h" height={220}>
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={summary.systemTimeSeries} margin={{ left: -20, top: 8 }}>
                  <CartesianGrid stroke="var(--color-border)" strokeDasharray="3 3" vertical={false} />
                  <XAxis
                    dataKey="time"
                    stroke="var(--color-muted-foreground)"
                    fontSize={11}
                    tickLine={false}
                    axisLine={false}
                    interval={1}
                  />
                  <YAxis
                    stroke="var(--color-muted-foreground)"
                    fontSize={12}
                    tickLine={false}
                    axisLine={false}
                    domain={[0, 100]}
                  />
                  <Tooltip contentStyle={chartTooltipStyle} />
                  <Line
                    type="monotone"
                    dataKey="memory"
                    stroke="var(--color-chart-5)"
                    strokeWidth={2.5}
                    dot={false}
                    name="Memory %"
                  />
                </LineChart>
              </ResponsiveContainer>
            </ChartCard>

            <ChartCard title="Response Time" description="p95 latency, milliseconds" height={220}>
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={summary.systemTimeSeries} margin={{ left: -20, top: 8 }}>
                  <CartesianGrid stroke="var(--color-border)" strokeDasharray="3 3" vertical={false} />
                  <XAxis
                    dataKey="time"
                    stroke="var(--color-muted-foreground)"
                    fontSize={11}
                    tickLine={false}
                    axisLine={false}
                    interval={1}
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
          </div>

          {/* Recent projects */}
          <Card>
            <CardHeader className="flex-row items-center justify-between space-y-0">
              <CardTitle className="text-[15px]">Recent Projects</CardTitle>
              <Button variant="ghost" size="sm">
                View all
              </Button>
            </CardHeader>
            <CardContent className="p-0">
              <ProjectTable projects={summary.recentProjects} />
            </CardContent>
          </Card>
        </div>
      )}
    </AppShell>
  )
}
