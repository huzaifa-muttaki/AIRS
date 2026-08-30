import { useState } from "react"
import { useNavigate, useSearchParams } from "react-router-dom"
import {
  ShieldCheck,
  Layers,
  Activity,
  Wrench,
  Gauge,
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
  RefreshCw,
  Link2,
  ShieldQuestion,
  CheckCircle2,
  XCircle,
  HelpCircle,
  AlertTriangle,
  Boxes,
  GitCompare,
} from "lucide-react"

import { AppShell } from "@/components/layout/AppShell"
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { ReportCard } from "@/components/shared/ReportCard"
import { RecommendationCard } from "@/components/shared/RecommendationCard"
import { LoadingState } from "@/components/common/LoadingState"
import { ErrorState } from "@/components/common/ErrorState"
import { EmptyState } from "@/components/common/EmptyState"
import { Reveal } from "@/components/motion/Reveal"
import { DeploymentReadinessCard } from "@/components/shared/DeploymentReadinessCard"
import { ReadinessScoreCard } from "@/components/shared/ReadinessScoreCard"
import { StaticAnalysisCard } from "@/components/shared/StaticAnalysisCard"
import { DependencyAnalysisCard } from "@/components/shared/DependencyAnalysisCard"
import { useReportByProject } from "@/hooks/queries/useReport"
import { useProjectProfile } from "@/hooks/queries/useProjectProfile"
import { useDeploymentReadinessByJob } from "@/hooks/queries/useDeploymentReadiness"
import { useRerunValidation } from "@/hooks/queries/useValidationJob"
import { PROJECT_TYPE_LABELS, type ProjectComponent } from "@/types/projectProfile"
import {
  COMPONENT_ROLE_LABELS,
  DEPLOYMENT_VERDICT_DESCRIPTIONS,
  DEPLOYMENT_VERDICT_LABELS,
  type DeploymentReadinessVerdict,
} from "@/types/deploymentValidation"
import { cn } from "@/lib/utils"

const VERDICT_ICON: Record<DeploymentReadinessVerdict, typeof CheckCircle2> = {
  ready: CheckCircle2,
  conditionally_ready: AlertTriangle,
  not_ready: XCircle,
  insufficient_evidence: HelpCircle,
}

const VERDICT_HERO_STYLES: Record<DeploymentReadinessVerdict, string> = {
  ready: "bg-success/12 text-success",
  conditionally_ready: "bg-warning/12 text-warning",
  not_ready: "bg-destructive/12 text-destructive",
  insufficient_evidence: "bg-secondary text-muted-foreground",
}

/** Copy for the weighted-score verdict. This heuristic is complementary
 * to the deployment verdict and never gates deployment — the wording
 * must never read as a deployment failure. Keys are ValidationVerdict
 * values plus "null". */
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

function ComponentDetailRow({ label, value }: { label: string; value: string | null }) {
  return (
    <div className="flex items-center justify-between gap-3 text-xs">
      <span className="text-muted-foreground">{label}</span>
      <span className={cn("text-right", value ? "text-foreground" : "italic text-muted-foreground/60")}>
        {value ?? "Not detected"}
      </span>
    </div>
  )
}

function ComponentBreakdown({ component }: { component: ProjectComponent }) {
  const otherLanguages = component.detectedLanguages.filter((lang) => lang !== component.primaryLanguage)

  return (
    <div className="flex flex-col gap-3 rounded-lg border border-border/70 bg-secondary/10 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <Badge>{COMPONENT_ROLE_LABELS[component.role]}</Badge>
        {component.primaryLanguage && <Badge variant="outline">{component.primaryLanguage}</Badge>}
        {component.framework && <Badge variant="outline">{component.framework}</Badge>}
        <span className="text-xs text-muted-foreground">{PROJECT_TYPE_LABELS[component.projectType]}</span>
      </div>

      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        <ComponentDetailRow label="Entry point" value={component.entryPoint} />
        <ComponentDetailRow label="Dependencies" value={component.dependencyManifest} />
        <ComponentDetailRow label="Tests" value={component.testFramework} />
        <ComponentDetailRow label="Build system" value={component.buildSystem} />
        <ComponentDetailRow label="Package manager" value={component.packageManager} />
        <ComponentDetailRow label="Start command" value={component.startCommand} />
      </div>

      {otherLanguages.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5 border-t border-border/60 pt-2.5">
          <span className="text-[10px] uppercase tracking-wide text-muted-foreground">Also detected</span>
          {otherLanguages.map((lang) => (
            <Badge key={lang} variant="outline" className="text-[10px]">
              {lang}
            </Badge>
          ))}
        </div>
      )}
    </div>
  )
}

const RECOMMENDATIONS_PREVIEW = 12

export default function ReadinessReport() {
  const [searchParams] = useSearchParams()
  const navigate = useNavigate()
  const projectId = searchParams.get("project") ?? undefined
  const [showAllRecs, setShowAllRecs] = useState(false)

  const { data: report, isPending, isError, error, refetch } = useReportByProject(projectId)
  const { data: profile } = useProjectProfile(projectId)
  const { matrix, isSlow: matrixSlow, hasGivenUp: matrixGaveUp } = useDeploymentReadinessByJob(report?.jobId)
  const rerun = useRerunValidation(projectId)

  if (!projectId) {
    return (
      <AppShell title="Deployment Readiness Report">
        <EmptyState
          title="No project selected"
          description="Open a report from a project row on the Dashboard or History page."
        />
      </AppShell>
    )
  }

  if (isPending) {
    return (
      <AppShell title="Deployment Readiness Report">
        <LoadingState label="Loading report…" />
      </AppShell>
    )
  }

  if (isError || !report) {
    return (
      <AppShell title="Deployment Readiness Report">
        <ErrorState message={error?.message ?? "Report not found"} onRetry={() => refetch()} />
      </AppShell>
    )
  }

  const scoreBreakdown = [
    { label: "Security", value: report.signals.securityScore, icon: ShieldCheck },
    { label: "Dependency Health", value: report.signals.dependencyHealth, icon: Boxes },
    { label: "Architecture", value: report.signals.architectureHealth, icon: Layers },
    { label: "Runtime Stability", value: report.signals.runtimeStability, icon: Activity },
    { label: "Maintainability", value: report.signals.maintainability, icon: Wrench },
    { label: "Resource Efficiency", value: report.signals.resourceEfficiency, icon: Server },
    { label: "Technical Debt", value: report.signals.technicalDebtScore, icon: GitCompare },
  ]

  const delta = report.scoreDeltaSinceLastRun
  const DeltaIcon = delta >= 0 ? TrendingUp : TrendingDown
  const isFirstRun = delta === 0 && report.signals.deploymentConfidence === null

  const recs = report.recommendations
  const visibleRecs = showAllRecs ? recs : recs.slice(0, RECOMMENDATIONS_PREVIEW)
  const scoreUnavailable =
    report.signals.deploymentConfidence === null ||
    report.signals.validationStatus === null ||
    report.signals.validationStatus === "Insufficient Evidence"
  const blockingChecks = (matrix?.checks ?? []).filter((c) => c.applicable && c.blocking && c.status === "fail")

  function rerunAnalysis() {
    rerun.mutate(undefined, { onSuccess: (job) => navigate(`/analysis/${job.id}`) })
  }

  async function copyLink() {
    try {
      await navigator.clipboard.writeText(window.location.href)
    } catch {
      /* clipboard blocked — no-op */
    }
  }

  const Verdict = matrix ? VERDICT_ICON[matrix.verdict] : ShieldQuestion

  return (
    <AppShell
      title="Deployment Readiness Report"
      description={`Generated ${new Date(report.generatedAt).toLocaleString("en-US", {
        dateStyle: "medium",
        timeStyle: "short",
      })}`}
      action={
        <div className="flex items-center gap-2">
          <Button variant="outline" size="sm" onClick={copyLink}>
            <Link2 /> Copy link
          </Button>
          <Button size="sm" onClick={rerunAnalysis} disabled={rerun.isPending}>
            <RefreshCw className={cn(rerun.isPending && "animate-spin")} />
            {rerun.isPending ? "Starting…" : "Re-run analysis"}
          </Button>
        </div>
      }
    >
      <div className="mx-auto flex max-w-5xl flex-col gap-6">
        {/* Verdict hero — the evidence-based Deployment Readiness verdict,
            not the weighted score. This is the answer to "should I deploy". */}
        <Reveal>
          <Card className="overflow-hidden border-primary/15">
            <CardContent className="flex flex-col gap-5 p-7">
              <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
                <div className="flex items-center gap-4">
                  <div
                    className={cn(
                      "flex size-14 shrink-0 items-center justify-center rounded-2xl",
                      matrix ? VERDICT_HERO_STYLES[matrix.verdict] : "bg-secondary text-muted-foreground",
                    )}
                  >
                    <Verdict className="size-7" />
                  </div>
                  <div className="flex flex-col gap-1">
                    <span className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                      Deployment Readiness
                    </span>
                    <span className="text-2xl font-semibold tracking-tight text-foreground">
                      {matrix
                        ? DEPLOYMENT_VERDICT_LABELS[matrix.verdict]
                        : matrixGaveUp
                          ? "Could not be determined"
                          : matrixSlow
                            ? "Still validating…"
                            : "Assessing…"}
                    </span>
                  </div>
                </div>
                <div className="flex flex-col items-start gap-2 text-xs text-muted-foreground sm:items-end">
                  {!isFirstRun && !scoreUnavailable && delta !== 0 && (
                    <span className="flex items-center gap-1.5">
                      <DeltaIcon className={cn("size-3.5", delta >= 0 ? "text-success" : "text-destructive")} />
                      {delta >= 0 ? "+" : ""}
                      {delta} pts readiness score vs. last run
                    </span>
                  )}
                  <span className="flex items-center gap-1.5">
                    <Gauge className="size-3.5" />
                    {report.linesAnalyzed > 0
                      ? `${report.linesAnalyzed.toLocaleString()} lines analyzed`
                      : "Source not analyzed — see Static Analysis below"}
                  </span>
                </div>
              </div>

              <p className="text-sm text-muted-foreground">
                {matrix
                  ? DEPLOYMENT_VERDICT_DESCRIPTIONS[matrix.verdict]
                  : matrixGaveUp
                    ? "Deployment validation did not finish within the expected time. Re-run the analysis to try again — the verdict is not being withheld, AIRS simply hasn't received a result back yet."
                    : matrixSlow
                      ? "Deployment validation is still running. Large projects can take several minutes — real dependency installs, builds and startup probes all run in an isolated sandbox. This page updates automatically the moment the verdict is ready."
                      : "AIRS is installing dependencies, building, and starting your project in an isolated sandbox to produce an evidence-based verdict."}
              </p>
              {matrix && <p className="text-sm font-medium text-foreground">{matrix.verdictReason}</p>}

              {blockingChecks.length > 0 && (
                <div className="flex flex-col gap-1.5 rounded-lg border border-destructive/20 bg-destructive/[0.05] p-3">
                  <span className="text-xs font-semibold uppercase tracking-wide text-destructive">
                    Blocking — must fix before deploying
                  </span>
                  {blockingChecks.map((c) => (
                    <span key={`${c.checkId}-${c.componentId ?? "p"}`} className="text-xs text-foreground">
                      {c.summary}
                    </span>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>
        </Reveal>

        {/* How to read this report — the two systems, side by side, so
            "Deployment: READY" next to "Score: unavailable" never reads
            as a contradiction. */}
        <Reveal delay={0.02}>
          <div className="grid grid-cols-1 gap-3 rounded-xl border border-border/70 bg-secondary/10 p-4 sm:grid-cols-2">
            <div className="flex flex-col gap-1">
              <span className="text-xs font-semibold text-foreground">Deployment validation {matrix ? `· ${DEPLOYMENT_VERDICT_LABELS[matrix.verdict]}` : ""}</span>
              <span className="text-xs text-muted-foreground">
                The deploy / no-deploy answer — built only from checks AIRS actually executed against your
                project (install, build, tests, startup, Docker, security).
              </span>
            </div>
            <div className="flex flex-col gap-1 sm:border-l sm:border-border/70 sm:pl-4">
              <span className="text-xs font-semibold text-foreground">
                Software readiness score{report.signals.deploymentConfidence !== null ? ` · ${report.signals.deploymentConfidence}/100` : ""}
              </span>
              <span className="text-xs text-muted-foreground">
                A complementary engineering heuristic (security, architecture, maintainability, dependencies).
                It never blocks deployment — a low score or an unavailable score does not mean the deployment
                checks failed.
              </span>
            </div>
          </div>
        </Reveal>

        {/* Per-check evidence matrix */}
        {matrix && matrix.checks.length > 0 && (
          <Reveal delay={0.03}>
            <DeploymentReadinessCard matrix={matrix} />
          </Reveal>
        )}
        {!matrix && !matrixGaveUp && (
          <Reveal delay={0.03}>
            <Card className="border-primary/15">
              <CardContent className="p-6">
                <LoadingState
                  label={
                    matrixSlow
                      ? "Still running deployment validation — large projects can take several minutes. This updates automatically."
                      : "Running deployment validation — installing dependencies, building, and testing can take a couple of minutes…"
                  }
                />
              </CardContent>
            </Card>
          </Reveal>
        )}

        {/* Static analysis — per-language, honest evidence states */}
        <Reveal delay={0.04}>
          <StaticAnalysisCard summary={report.staticAnalysis} />
        </Reveal>

        {/* Dependency analysis — per-ecosystem, honest evidence states */}
        <Reveal delay={0.045}>
          <DependencyAnalysisCard summary={report.dependencies} />
        </Reveal>

        {/* Recommendations — ranked worst-first, grounded in real findings */}
        <Reveal delay={0.05}>
          <Card>
            <CardHeader>
              <CardTitle>What to fix</CardTitle>
              <CardDescription>
                {recs.length > 0
                  ? "Findings from static analysis, dependency scanning and runtime — most severe first"
                  : "Findings from static analysis, dependency scanning and runtime"}
              </CardDescription>
            </CardHeader>
            <CardContent className="flex flex-col gap-3">
              {recs.length === 0 ? (
                <EmptyState
                  title="No findings"
                  description="Nothing AIRS measured is outside threshold. The deployment readiness verdict above still reflects what could and couldn't be assessed."
                />
              ) : (
                <>
                  {visibleRecs.map((rec) => (
                    <RecommendationCard key={rec.id} recommendation={rec} />
                  ))}
                  {recs.length > RECOMMENDATIONS_PREVIEW && (
                    <Button variant="outline" size="sm" className="self-center" onClick={() => setShowAllRecs((v) => !v)}>
                      {showAllRecs ? "Show fewer" : `Show all ${recs.length} findings`}
                    </Button>
                  )}
                </>
              )}
            </CardContent>
          </Card>
        </Reveal>

        {/* Software Readiness Score — the language-neutral, evidence-first
            model (Milestone 4). Complementary to the verdict above, not it. */}
        <Reveal delay={0.08}>
          <ReadinessScoreCard
            readiness={matrix?.readiness}
            legacyScore={report.signals.deploymentConfidence}
          />
        </Reveal>

        {/* Legacy engineering signals — retained for trend history and as
            supplementary detail; the headline score is the model above. */}
        <Reveal delay={0.085}>
          <Card>
            <CardHeader>
              <CardTitle>Engineering signals</CardTitle>
              <CardDescription>
                Supplementary per-signal detail from static, dependency and runtime analysis.
              </CardDescription>
            </CardHeader>
            <CardContent className="flex flex-col gap-4">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                {scoreBreakdown.map((item) => (
                  <ReportCard key={item.label} label={item.label} value={item.value} icon={item.icon} />
                ))}
              </div>
              <div className="flex flex-wrap gap-4 border-t border-border pt-3 text-xs text-muted-foreground">
                <span>
                  Critical findings:{" "}
                  <span className="font-semibold text-foreground">{report.signals.criticalFindingsCount}</span>
                </span>
                <span>
                  Need human attention:{" "}
                  <span className="font-semibold text-foreground">
                    {report.signals.humanAttentionRequiredCount}
                  </span>
                </span>
                <span>
                  Deployment cost risk: <span className="font-semibold text-foreground">{report.cloudCostRisk}</span>
                </span>
              </div>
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
                  A plain-language explanation of the measured findings — the scores and verdict are not
                  AI-calculated
                </CardDescription>
              </div>
            </CardHeader>
            <CardContent>
              <p className="text-sm leading-relaxed text-muted-foreground">
                {report.aiExplanation ?? "An AI summary wasn't generated for this report (no API key configured, or the request failed)."}
              </p>
            </CardContent>
          </Card>
        </Reveal>

        {/* Project Profile — context on what AIRS detected */}
        {profile && (
          <Reveal delay={0.12}>
            <Card>
              <CardHeader className="flex-row items-center gap-2.5 space-y-0">
                <div className="flex size-8 items-center justify-center rounded-lg bg-secondary text-foreground">
                  <Fingerprint className="size-4" />
                </div>
                <div className="flex flex-col gap-0.5">
                  <CardTitle>Project Profile</CardTitle>
                  <CardDescription>What AIRS detected about this project, evidence-based</CardDescription>
                </div>
                <Badge variant="outline" className="ml-auto shrink-0 capitalize text-muted-foreground">
                  {profile.detectionConfidence} confidence
                </Badge>
              </CardHeader>
              <CardContent className="flex flex-col gap-5">
                {profile.components.length > 1 ? (
                  <div className="flex flex-col gap-3">
                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                      {profile.components.map((component) => (
                        <ComponentBreakdown key={component.id} component={component} />
                      ))}
                    </div>
                    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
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
                    </div>
                  </div>
                ) : (
                  <>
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
                      <ProfileField
                        icon={Terminal}
                        label="Start command"
                        value={profile.components[0]?.startCommand ?? null}
                      />
                    </div>
                  </>
                )}
              </CardContent>
            </Card>
          </Reveal>
        )}

        {rerun.isError && (
          <ErrorState title="Couldn't start a new analysis" message={rerun.error.message} />
        )}
      </div>
    </AppShell>
  )
}
