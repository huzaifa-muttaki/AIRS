import { useNavigate } from "react-router-dom"
import { ArrowRight, CloudCog, Plus, UserCheck } from "lucide-react"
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
import { ChartCard } from "@/components/shared/ChartCard"
import { ProjectTable } from "@/components/shared/ProjectTable"
import { SignalRadar } from "@/components/shared/SignalRadar"
import { RecommendationCard } from "@/components/shared/RecommendationCard"
import { StatusBadge } from "@/components/shared/StatusBadge"
import { LoadingState } from "@/components/common/LoadingState"
import { ErrorState } from "@/components/common/ErrorState"
import { EmptyState } from "@/components/common/EmptyState"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Reveal } from "@/components/motion/Reveal"
import { useDashboardSummary } from "@/hooks/queries/useDashboardSummary"
import { DEPLOYMENT_VERDICT_LABELS } from "@/types/deploymentValidation"
import { formatRelativeDate } from "@/lib/utils"

const chartTooltipStyle = {
  background: "var(--color-popover)",
  border: "1px solid var(--color-border)",
  borderRadius: 8,
  fontSize: 12,
  padding: "8px 12px",
}

// The compact numeric readout beside the radar — a small, deliberate subset
// of EngineeringSignals, not every field the model supports.
const SIGNAL_STRIP: { key: "securityScore" | "runtimeStability" | "architectureHealth" | "dependencyHealth" | "maintainability"; label: string }[] = [
  { key: "securityScore", label: "Security" },
  { key: "runtimeStability", label: "Runtime Stability" },
  { key: "architectureHealth", label: "Architecture Health" },
  { key: "dependencyHealth", label: "Dependency Health" },
  { key: "maintainability", label: "Maintainability" },
]

export default function Dashboard() {
  const navigate = useNavigate()
  const { data: summary, isPending, isError, error, refetch } = useDashboardSummary()

  const primaryProject = summary?.recentProjects.find((p) => p.id === summary.primaryProjectId)

  return (
    <AppShell
      title="Dashboard"
      description="Here's the health of your software landscape"
      action={
        <Button size="sm" onClick={() => navigate("/upload")}>
          <Plus /> New Analysis
        </Button>
      }
    >
      {isPending ? (
        <LoadingState label="Loading dashboard…" />
      ) : isError ? (
        <ErrorState message={error.message} onRetry={() => refetch()} />
      ) : (
        <div className="mx-auto flex max-w-6xl flex-col gap-8">
          {/* Hero — leads with the evidence-based Deployment Readiness
              verdict for the most recently validated project. The
              weighted score is shown alongside as the complementary
              heuristic, not the headline. */}
          <Reveal>
            <Card className="overflow-hidden">
              <CardContent className="flex flex-col gap-6 p-6 sm:flex-row sm:items-center sm:justify-between">
                <div className="flex flex-col gap-3">
                  <span className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                    {primaryProject ? `Deployment readiness · ${primaryProject.name}` : "Deployment readiness"}
                  </span>
                  <div className="flex flex-wrap items-center gap-2">
                    {summary.primaryProjectVerdict ? (
                      <StatusBadge
                        status={DEPLOYMENT_VERDICT_LABELS[summary.primaryProjectVerdict]}
                        className="text-base"
                      />
                    ) : (
                      <Badge variant="outline" className="text-muted-foreground">
                        {summary.primaryProjectId ? "Assessing…" : "No analyses yet"}
                      </Badge>
                    )}
                    <span className="text-xs text-muted-foreground">
                      Last analysis: {formatRelativeDate(primaryProject?.lastValidatedAt)}
                    </span>
                  </div>
                  {summary.primaryProjectVerdictReason && (
                    <p className="max-w-md text-sm text-muted-foreground">{summary.primaryProjectVerdictReason}</p>
                  )}
                  <div className="flex items-center gap-3 text-sm">
                    <span className="text-muted-foreground">
                      Software readiness score:{" "}
                      <span className="font-semibold text-foreground">
                        {summary.signals.deploymentConfidence === null
                          ? "not available"
                          : `${summary.signals.deploymentConfidence}/100`}
                      </span>
                      <span className="ml-1 text-xs">(complementary heuristic — doesn't gate deployment)</span>
                    </span>
                  </div>
                  {summary.primaryProjectId && (
                    <button
                      onClick={() => navigate(`/report?project=${summary.primaryProjectId}`)}
                      className="flex w-fit items-center gap-1 text-sm font-medium text-foreground underline-offset-4 hover:underline"
                    >
                      View full report <ArrowRight className="size-3.5" />
                    </button>
                  )}
                </div>

                {summary.readinessTrend.length >= 2 ? (
                  <div className="h-24 w-full sm:w-64">
                    <ResponsiveContainer width="100%" height="100%">
                      <AreaChart data={summary.readinessTrend} margin={{ top: 4, bottom: 4 }}>
                        <defs>
                          <linearGradient id="heroSparkline" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="0%" stopColor="var(--color-foreground)" stopOpacity={0.25} />
                            <stop offset="100%" stopColor="var(--color-foreground)" stopOpacity={0} />
                          </linearGradient>
                        </defs>
                        <Tooltip contentStyle={chartTooltipStyle} labelStyle={{ color: "var(--color-muted-foreground)" }} />
                        <Area
                          type="monotone"
                          dataKey="readiness"
                          stroke="var(--color-foreground)"
                          strokeWidth={2}
                          fill="url(#heroSparkline)"
                          name="Readiness score"
                        />
                      </AreaChart>
                    </ResponsiveContainer>
                  </div>
                ) : (
                  <span className="text-xs text-muted-foreground sm:w-64 sm:text-right">
                    Run this project again to see a score trend
                  </span>
                )}
              </CardContent>
            </Card>
          </Reveal>

          {/* Engineering health — signals as a shape, not six colored boxes. */}
          <Reveal delay={0.05}>
            <Card>
              <CardHeader className="flex-row items-center justify-between space-y-0">
                <CardTitle className="text-[15px]">Engineering Signals</CardTitle>
                <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                  <CloudCog className="size-3.5" />
                  Cloud cost risk: <span className="font-medium text-foreground">{summary.cloudCostRisk}</span>
                </div>
              </CardHeader>
              <CardContent className="grid grid-cols-1 gap-6 sm:grid-cols-2">
                <div className="h-64">
                  <SignalRadar signals={summary.signals} />
                </div>
                <div className="flex flex-col justify-center gap-4">
                  {SIGNAL_STRIP.map((s) => {
                    const value = summary.signals[s.key]
                    return (
                      <div key={s.key} className="flex items-center justify-between gap-3">
                        <span className="text-sm text-muted-foreground">{s.label}</span>
                        <div className="flex items-center gap-2">
                          <div className="h-1.5 w-24 overflow-hidden rounded-full bg-secondary">
                            <div
                              className="h-full rounded-full bg-foreground/70"
                              style={{ width: `${value ?? 0}%` }}
                            />
                          </div>
                          <span className="w-8 text-right text-sm font-medium text-foreground">
                            {value ?? "—"}
                          </span>
                        </div>
                      </div>
                    )
                  })}
                </div>
              </CardContent>
            </Card>
          </Reveal>

          {/* Runtime — real per-interval CPU/memory samples from the most
              recent analysis's sandbox load test. Hidden entirely when
              runtime monitoring didn't run (no Dockerfile, k6 missing),
              rather than showing empty chart shells. */}
          {summary.systemTimeSeries.length > 0 && (
            <Reveal delay={0.1}>
              <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                <ChartCard title="CPU Usage" description="Sandbox container, most recent load test" height={180}>
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart data={summary.systemTimeSeries} margin={{ left: -20, top: 8 }}>
                      <defs>
                        <linearGradient id="cpuFill" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="0%" stopColor="var(--color-foreground)" stopOpacity={0.25} />
                          <stop offset="100%" stopColor="var(--color-foreground)" stopOpacity={0} />
                        </linearGradient>
                      </defs>
                      <CartesianGrid stroke="var(--color-border)" strokeDasharray="3 3" vertical={false} />
                      <XAxis dataKey="time" hide />
                      <YAxis stroke="var(--color-muted-foreground)" fontSize={11} tickLine={false} axisLine={false} domain={[0, 100]} width={28} />
                      <Tooltip contentStyle={chartTooltipStyle} />
                      <Area type="monotone" dataKey="cpu" stroke="var(--color-foreground)" strokeWidth={2} fill="url(#cpuFill)" name="CPU %" />
                    </AreaChart>
                  </ResponsiveContainer>
                </ChartCard>

                <ChartCard title="Memory Usage" description="Sandbox container, most recent load test" height={180}>
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={summary.systemTimeSeries} margin={{ left: -20, top: 8 }}>
                      <CartesianGrid stroke="var(--color-border)" strokeDasharray="3 3" vertical={false} />
                      <XAxis dataKey="time" hide />
                      <YAxis stroke="var(--color-muted-foreground)" fontSize={11} tickLine={false} axisLine={false} domain={[0, 100]} width={28} />
                      <Tooltip contentStyle={chartTooltipStyle} />
                      <Line type="monotone" dataKey="memory" stroke="var(--color-muted-foreground)" strokeWidth={2} dot={false} name="Memory %" />
                    </LineChart>
                  </ResponsiveContainer>
                </ChartCard>
              </div>
            </Reveal>
          )}

          {/* Recent analyses */}
          <Reveal delay={0.15}>
            <Card>
              <CardHeader className="flex-row items-center justify-between space-y-0">
                <CardTitle className="text-[15px]">Recent Analyses</CardTitle>
                <Button variant="ghost" size="sm" onClick={() => navigate("/history")}>
                  View all
                </Button>
              </CardHeader>
              <CardContent className="p-0">
                <ProjectTable projects={summary.recentProjects} />
              </CardContent>
            </Card>
          </Reveal>

          {/* Findings — what needs a decision, not just what happened. */}
          <Reveal delay={0.2}>
            <Card>
              <CardHeader className="flex-row items-center justify-between space-y-0">
                <CardTitle className="text-[15px]">Recent Findings</CardTitle>
                <div className="flex items-center gap-3">
                  {summary.signals.humanAttentionRequiredCount > 0 && (
                    <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                      <UserCheck className="size-3.5" />
                      {summary.signals.humanAttentionRequiredCount} need human attention
                    </div>
                  )}
                  {summary.primaryProjectId && (
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => navigate(`/report?project=${summary.primaryProjectId}`)}
                    >
                      View all findings
                    </Button>
                  )}
                </div>
              </CardHeader>
              <CardContent className="flex flex-col gap-3">
                {summary.topFindings.length === 0 ? (
                  <EmptyState title="No open findings" description="Everything measured is within threshold." />
                ) : (
                  summary.topFindings.map((finding) => (
                    <RecommendationCard key={finding.id} recommendation={finding} />
                  ))
                )}
              </CardContent>
            </Card>
          </Reveal>
        </div>
      )}
    </AppShell>
  )
}
