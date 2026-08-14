import { useSearchParams } from "react-router-dom"
import {
  ShieldCheck,
  Layers,
  Activity,
  Wrench,
  Gauge,
  Download,
  Sparkles,
  TrendingUp,
  TrendingDown,
  Server,
} from "lucide-react"

import { AppShell } from "@/components/layout/AppShell"
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { ScoreRing } from "@/components/shared/ScoreRing"
import { ReportCard } from "@/components/shared/ReportCard"
import { RecommendationCard } from "@/components/shared/RecommendationCard"
import { StatusBadge } from "@/components/shared/StatusBadge"
import { LoadingState } from "@/components/common/LoadingState"
import { ErrorState } from "@/components/common/ErrorState"
import { EmptyState } from "@/components/common/EmptyState"
import { Reveal } from "@/components/motion/Reveal"
import { useReportByProject } from "@/hooks/queries/useReport"
import { cn } from "@/lib/utils"

export default function ReadinessReport() {
  const [searchParams] = useSearchParams()
  const projectId = searchParams.get("project") ?? undefined

  const { data: report, isPending, isError, error, refetch } = useReportByProject(projectId)

  if (!projectId) {
    return (
      <AppShell title="Production Readiness Report">
        <EmptyState
          title="No project selected"
          description="Open a report from a project row on the Dashboard, History, or Projects page."
        />
      </AppShell>
    )
  }

  if (isPending) {
    return (
      <AppShell title="Production Readiness Report">
        <LoadingState label="Loading report…" />
      </AppShell>
    )
  }

  if (isError || !report) {
    return (
      <AppShell title="Production Readiness Report">
        <ErrorState message={error?.message ?? "Report not found"} onRetry={() => refetch()} />
      </AppShell>
    )
  }

  const scoreBreakdown = [
    { label: "Security", value: report.signals.securityScore, icon: ShieldCheck },
    { label: "Architecture", value: report.signals.architectureHealth, icon: Layers },
    { label: "Runtime Stability", value: report.signals.runtimeStability, icon: Activity },
    { label: "Maintainability", value: report.signals.maintainability, icon: Wrench },
    { label: "Resource Efficiency", value: report.signals.resourceEfficiency, icon: Server },
  ]

  const delta = report.scoreDeltaSinceLastRun
  const DeltaIcon = delta >= 0 ? TrendingUp : TrendingDown

  return (
    <AppShell
      title="Production Readiness Report"
      description={`Generated ${new Date(report.generatedAt).toLocaleString("en-US", {
        dateStyle: "medium",
        timeStyle: "short",
      })}`}
      action={
        <Button>
          <Download /> Download Report
        </Button>
      }
    >
      <div className="mx-auto flex max-w-5xl flex-col gap-6">
        {/* Hero */}
        <Reveal>
        <Card className="overflow-hidden">
          <div className="relative">
            <div
              className="absolute inset-0 opacity-15"
              style={{
                background:
                  "radial-gradient(circle at 15% 20%, var(--color-foreground) 0%, transparent 45%)",
              }}
            />
            <CardContent className="relative flex flex-col gap-6 p-7 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex items-center gap-5">
                <ScoreRing
                  value={report.signals.deploymentConfidence}
                  size={96}
                  strokeWidth={7}
                  tone="primary"
                >
                  <div className="flex flex-col items-center">
                    <span className="text-2xl font-bold text-foreground">
                      {report.signals.deploymentConfidence === null
                        ? "—"
                        : `${report.signals.deploymentConfidence}%`}
                    </span>
                  </div>
                </ScoreRing>
                <div className="flex flex-col gap-2">
                  <span className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                    Deployment Confidence
                  </span>
                  <div className="flex flex-wrap items-center gap-2">
                    {report.signals.validationStatus === null ? (
                      <Badge variant="outline" className="text-muted-foreground">
                        Not yet scored
                      </Badge>
                    ) : (
                      <StatusBadge status={report.signals.validationStatus} className="text-sm" />
                    )}
                    <Badge variant="outline" className="text-muted-foreground">
                      Deployment Risk: {report.cloudCostRisk}
                    </Badge>
                  </div>
                  <p className="max-w-md text-sm text-muted-foreground">
                    {report.signals.validationStatus === "Insufficient Evidence"
                      ? "Not enough real evidence was gathered to assess production readiness — see the score breakdown and findings below for what was and wasn't analyzed."
                      : "This project meets baseline reliability and security thresholds for a staging deployment, with engineering gaps to close before general availability."}
                  </p>
                </div>
              </div>

              <div className="flex flex-col items-start gap-3 rounded-xl border border-border/70 bg-background/40 p-4 sm:items-end">
                <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                  <DeltaIcon className={cn("size-3.5", delta >= 0 ? "text-success" : "text-destructive")} />
                  {delta >= 0 ? "+" : ""}
                  {delta} pts since last analysis
                </div>
                <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                  <Gauge className="size-3.5" />
                  {report.linesAnalyzed.toLocaleString()} lines analyzed
                </div>
              </div>
            </CardContent>
          </div>
        </Card>
        </Reveal>

        {/* Score breakdown */}
        <Reveal delay={0.05}>
        <Card>
          <CardHeader>
            <CardTitle>Score Breakdown</CardTitle>
            <CardDescription>
              Weighted engineering metrics — not AI-generated, derived from static analysis and
              sandbox telemetry
            </CardDescription>
          </CardHeader>
          <CardContent className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {scoreBreakdown.map((item) => (
              <ReportCard key={item.label} label={item.label} value={item.value} icon={item.icon} />
            ))}
          </CardContent>
        </Card>
        </Reveal>

        {/* AI explanation */}
        <Reveal delay={0.1}>
        <Card className="border-accent/20">
          <CardHeader className="flex-row items-center gap-2.5 space-y-0">
            <div className="flex size-8 items-center justify-center rounded-lg bg-accent/12 text-accent">
              <Sparkles className="size-4" />
            </div>
            <div className="flex flex-col gap-0.5">
              <CardTitle>AI Engineering Summary</CardTitle>
              <CardDescription>
                Generated explanation of measured findings — the score above is not AI-calculated
              </CardDescription>
            </div>
          </CardHeader>
          <CardContent>
            <p className="text-sm leading-relaxed text-muted-foreground">
              {report.aiExplanation ?? "AI explanation unavailable for this report."}
            </p>
          </CardContent>
        </Card>
        </Reveal>

        {/* Recommendations */}
        <Reveal delay={0.15}>
        <Card>
          <CardHeader>
            <CardTitle>Recommendations</CardTitle>
            <CardDescription>Prioritized by impact on deployment confidence score</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-3">
            {report.recommendations.map((rec) => (
              <RecommendationCard key={rec.id} recommendation={rec} />
            ))}
          </CardContent>
        </Card>
        </Reveal>

        <div className="flex justify-end pb-2">
          <Button size="lg">
            <Download /> Download Full Report (PDF)
          </Button>
        </div>
      </div>
    </AppShell>
  )
}
