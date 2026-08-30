import { useEffect, useState } from "react"
import { useNavigate, useParams } from "react-router-dom"
import { CheckCircle2, Loader2, Sparkles, XCircle, Ban } from "lucide-react"

import { AppShell } from "@/components/layout/AppShell"
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card"
import { Progress } from "@/components/ui/progress"
import { Button } from "@/components/ui/button"
import { LoadingState } from "@/components/common/LoadingState"
import { ErrorState } from "@/components/common/ErrorState"
import { ProgressTimeline, type TimelineStep } from "@/components/shared/ProgressTimeline"
import { useValidationJob, useCancelValidation } from "@/hooks/queries/useValidationJob"
import { PIPELINE_STAGES, getStageDefinition } from "@/config/pipeline"
import { isJobTerminal } from "@/types/validation"
import type { StageEvent } from "@/types/validation"
import { cn } from "@/lib/utils"

/** Past this long with no terminal state, gently surface that the run may
 * be stuck and offer a way out — the backend watchdog will also fail a
 * genuinely-dead job on its own, but the user shouldn't have to wait for
 * that or guess. */
const SLOW_RUN_HINT_MS = 4 * 60 * 1000

function formatElapsed(ms: number): string {
  const s = Math.floor(ms / 1000)
  if (s < 60) return `${s}s`
  const m = Math.floor(s / 60)
  return `${m}m ${s % 60}s`
}

function stageDuration(event: StageEvent): string | undefined {
  if (!event.startedAt || !event.completedAt) return undefined
  const ms = new Date(event.completedAt).getTime() - new Date(event.startedAt).getTime()
  if (ms < 1000) return `${ms}ms`
  return `${(ms / 1000).toFixed(1)}s`
}

function toTimelineStep(event: StageEvent): TimelineStep {
  const def = getStageDefinition(event.stage)
  const statusMap: Record<StageEvent["status"], TimelineStep["status"]> = {
    completed: "completed",
    in_progress: "running",
    pending: "waiting",
    failed: "failed",
  }
  return {
    id: event.stage,
    title: def?.title ?? event.stage,
    description: def?.description ?? "",
    status: statusMap[event.status],
    detail: event.detail ?? undefined,
    duration: stageDuration(event),
  }
}

export default function AnalysisProgress() {
  const { jobId } = useParams<{ jobId: string }>()
  const navigate = useNavigate()
  const [dots, setDots] = useState(1)
  const [now, setNow] = useState(() => Date.now())

  const { data: job, isPending, isError, error, refetch } = useValidationJob(jobId)
  const cancel = useCancelValidation(jobId)

  useEffect(() => {
    const interval = setInterval(() => {
      setDots((d) => (d % 3) + 1)
      setNow(Date.now())
    }, 500)
    return () => clearInterval(interval)
  }, [])

  if (isPending) {
    return (
      <AppShell title="Analysis in Progress">
        <LoadingState label="Connecting to validation job…" />
      </AppShell>
    )
  }

  if (isError || !job) {
    return (
      <AppShell title="Analysis in Progress">
        <ErrorState message={error?.message ?? "Validation job not found"} onRetry={() => refetch()} />
      </AppShell>
    )
  }

  const completedCount = job.stages.filter((s) => s.status === "completed").length
  const hasInProgress = job.stages.some((s) => s.status === "in_progress")
  const overallProgress = Math.round(
    ((completedCount + (hasInProgress ? 0.5 : 0)) / PIPELINE_STAGES.length) * 100,
  )
  const terminal = isJobTerminal(job)
  const succeeded = job.outcome === "passed"
  const cancelled = job.outcome === "cancelled"
  const currentStageDef = getStageDefinition(job.currentStage)

  const elapsedMs = now - new Date(job.startedAt).getTime()
  const showSlowHint = !terminal && elapsedMs > SLOW_RUN_HINT_MS

  const failedStage = terminal && !succeeded && !cancelled
    ? job.stages.find((s) => s.status === "failed")
    : undefined
  const failedStageDef = failedStage ? getStageDefinition(failedStage.stage) : undefined

  return (
    <AppShell title="Analysis in Progress" description={`${job.projectName} · Validation job ${job.id}`}>
      <div className="mx-auto flex max-w-3xl flex-col gap-6">
        <Card className="glow-primary">
          <CardContent className="flex flex-col gap-4 p-6">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-3">
                <div
                  className={cn(
                    "flex size-11 items-center justify-center rounded-xl",
                    terminal && !succeeded ? "bg-destructive/12 text-destructive" : "bg-primary/12 text-primary",
                    cancelled && "bg-secondary text-muted-foreground",
                  )}
                >
                  {terminal ? (
                    succeeded ? (
                      <CheckCircle2 className="size-5.5" />
                    ) : cancelled ? (
                      <Ban className="size-5.5" />
                    ) : (
                      <XCircle className="size-5.5" />
                    )
                  ) : (
                    <Loader2 className="size-5.5 animate-spin" />
                  )}
                </div>
                <div className="flex flex-col gap-0.5">
                  <span className="text-sm font-semibold text-foreground">
                    {!terminal
                      ? `${currentStageDef?.title ?? "Processing"}${".".repeat(dots)}`
                      : succeeded
                        ? "Production readiness assessment complete"
                        : cancelled
                          ? "Validation cancelled"
                          : "Validation stopped"}
                  </span>
                  <span className="text-xs text-muted-foreground">
                    {!terminal
                      ? `Validation pipeline running · ${formatElapsed(elapsedMs)} elapsed`
                      : succeeded
                        ? "Report generated"
                        : cancelled
                          ? "No report was generated"
                          : "The pipeline did not finish — see the failed stage below"}
                  </span>
                </div>
              </div>
              <div className="flex items-center gap-3">
                <span className="text-2xl font-semibold tabular-nums text-foreground">{overallProgress}%</span>
                {!terminal && (
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => cancel.mutate()}
                    disabled={cancel.isPending}
                  >
                    {cancel.isPending ? "Cancelling…" : "Cancel"}
                  </Button>
                )}
              </div>
            </div>
            <Progress value={overallProgress} />
            {cancel.isError && (
              <p className="text-xs text-destructive">{cancel.error.message}</p>
            )}
            {showSlowHint && (
              <p className="rounded-md bg-warning/10 px-3 py-2 text-xs text-warning">
                This is taking longer than a typical run. If it doesn't progress, cancel and start a new
                analysis — AIRS will also stop it automatically if the worker has stopped responding.
              </p>
            )}
          </CardContent>
        </Card>

        {failedStage && (
          <Card className="border-destructive/25 bg-destructive/[0.04]">
            <CardHeader>
              <CardTitle className="text-[15px] text-destructive">
                Stopped at: {failedStageDef?.title ?? failedStage.stage}
              </CardTitle>
              <CardDescription>{failedStageDef?.description}</CardDescription>
            </CardHeader>
            <CardContent>
              <p className="rounded-md bg-background/60 px-3 py-2 font-mono text-xs text-foreground">
                {failedStage.error ?? "No error detail was recorded."}
              </p>
            </CardContent>
          </Card>
        )}

        <Card>
          <CardHeader>
            <CardTitle>Validation Pipeline</CardTitle>
            <CardDescription>
              AIRS runs {PIPELINE_STAGES.length} sequential stages to build your validation report
            </CardDescription>
          </CardHeader>
          <CardContent>
            <ProgressTimeline steps={job.stages.map(toTimelineStep)} />
          </CardContent>
        </Card>

        {!terminal && (
          <Card className="border-accent/20 bg-accent/4">
            <CardContent className="flex items-center gap-3 p-4">
              <Sparkles className="size-4.5 shrink-0 text-accent" />
              <p className="text-sm text-muted-foreground">
                Engineering signals are always calculated from measured metrics — the AI stage only writes a
                plain-language explanation of what was found, never the scores.
              </p>
            </CardContent>
          </Card>
        )}

        <div className="flex justify-end gap-2">
          {terminal && !succeeded && (
            <Button variant="outline" onClick={() => navigate(`/upload`)}>
              Start a new analysis
            </Button>
          )}
          <Button
            onClick={() => navigate(`/report?project=${job.projectId}`)}
            disabled={!succeeded}
          >
            {!terminal ? "Waiting for report…" : succeeded ? "View Report" : "No report available"}
          </Button>
        </div>
      </div>
    </AppShell>
  )
}
