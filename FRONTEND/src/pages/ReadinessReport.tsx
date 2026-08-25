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
  Fingerprint,
  Terminal,
  Package,
  TestTube2,
  Container,
  Rocket,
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
import { DeploymentReadinessCard, DeploymentReadinessPending } from "@/components/shared/DeploymentReadinessCard"
import { useReportByProject } from "@/hooks/queries/useReport"
import { useProjectProfile } from "@/hooks/queries/useProjectProfile"
import { useDeploymentReadinessByProject } from "@/hooks/queries/useDeploymentReadiness"
import { PROJECT_TYPE_LABELS } from "@/types/projectProfile"
import { cn } from "@/lib/utils"

function ProfileField({
  icon: Icon,
  label,
  value,
}: {
  icon: typeof Terminal
  label: string
  value: string | null
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <span className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
        <Icon className="size-3.5" /> {label}
      </span>
      <span className={cn("text-sm", value ? "text-foreground" : "italic text-muted-foreground/60")}>
        {value ?? "Not detected"}
      </span>
    </div>
  )
}

export default function ReadinessReport() {
  const [searchParams] = useSearchParams()
  const projectId = searchParams.get("project") ?? undefined

  const { data: report, isPending, isError, error, refetch } = useReportByProject(projectId)
  const { data: profile } = useProjectProfile(projectId)
  const { data: deploymentReadiness } = useDeploymentReadinessByProject(projectId)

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

        {/* Project Profile — Project Understanding layer. Only rendered
            once detection has actually produced something; while it's
            still running (or wasn't triggered, e.g. a GitHub-source
            project) the section simply doesn't appear, rather than
            showing a wall of "Not detected". */}
        {profile && (
          <Reveal delay={0.03}>
            <Card>
              <CardHeader className="flex-row items-center gap-2.5 space-y-0">
                <div className="flex size-8 items-center justify-center rounded-lg bg-secondary text-foreground">
                  <Fingerprint className="size-4" />
                </div>
                <div className="flex flex-col gap-0.5">
                  <CardTitle>Project Profile</CardTitle>
                  <CardDescription>What AIRS detected about this project, evidence-based</CardDescription>
                </div>
                <Badge variant="outline" className="ml-auto shrink-0 text-muted-foreground capitalize">
                  {profile.detectionConfidence} confidence
                </Badge>
              </CardHeader>
              <CardContent className="flex flex-col gap-5">
                <div className="flex flex-wrap items-center gap-2">
                  {profile.primaryLanguage && <Badge>{profile.primaryLanguage}</Badge>}
                  {profile.framework && <Badge variant="outline">{profile.framework}</Badge>}
                  <Badge variant="outline">{PROJECT_TYPE_LABELS[profile.projectType]}</Badge>
                </div>
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
                  <ProfileField icon={Terminal} label="Entry point" value={profile.entryPoint} />
                  <ProfileField icon={Package} label="Dependencies" value={profile.dependencyManifest} />
                  <ProfileField icon={TestTube2} label="Tests" value={profile.testFramework} />
                  <ProfileField
                    icon={Container}
                    label="Containerization"
                    value={profile.dockerDetected ? "Dockerfile detected" : null}
                  />
                  <ProfileField
                    icon={Rocket}
                    label="Deployment configuration"
                    value={profile.deploymentConfigDetected ? "Detected" : null}
                  />
                  <ProfileField icon={Package} label="Build system" value={profile.buildSystem} />
                </div>
              </CardContent>
            </Card>
          </Reveal>
        )}

        {/* Deployment Readiness — Phase 2's evidence-based validation
            matrix. Deliberately separate from the Software Readiness
            Score above (deploymentConfidence is untouched by this). An
            explicit "still running" state is shown while it's in
            flight (profile exists, so validation was dispatched, but
            hasn't produced a matrix yet) rather than letting the card
            silently pop in once it's ready. If no profile was ever
            produced (e.g. a GitHub source with nothing to validate),
            deployment validation never runs, so nothing is shown here —
            matching the Project Profile card's own behavior above. */}
        {deploymentReadiness ? (
          <Reveal delay={0.04}>
            <DeploymentReadinessCard matrix={deploymentReadiness} />
          </Reveal>
        ) : (
          profile && (
            <Reveal delay={0.04}>
              <DeploymentReadinessPending />
            </Reveal>
          )
        )}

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
