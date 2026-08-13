import { useEffect, useState } from "react"
import { useNavigate, useParams } from "react-router-dom"
import { CheckCircle2, Loader2, Sparkles, XCircle } from "lucide-react"

import { AppShell } from "@/components/layout/AppShell"
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card"
import { Progress } from "@/components/ui/progress"
import { Button } from "@/components/ui/button"
import { LoadingState } from "@/components/common/LoadingState"
import { ErrorState } from "@/components/common/ErrorState"
import { ProgressTimeline, type TimelineStep } from "@/components/shared/ProgressTimeline"
import { useValidationJob } from "@/hooks/queries/useValidationJob"
import { PIPELINE_STAGES, getStageDefinition } from "@/config/pipeline"
import { isJobTerminal } from "@/types/validation"
import type { StageEvent } from "@/types/validation"
import { cn } from "@/lib/utils"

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
    detail: event.detail,
  }
}

export default function AnalysisProgress() {
  const { jobId } = useParams<{ jobId: string }>()
  const navigate = useNavigate()
  const [dots, setDots] = useState(1)

  const { data: job, isPending, isError, error, refetch } = useValidationJob(jobId)

  useEffect(() => {
    const interval = setInterval(() => setDots((d) => (d % 3) + 1), 500)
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
    ((completedCount + (hasInProgress ? 0.5 : 0)) / PIPELINE_STAGES.length) * 100
  )
  const terminal = isJobTerminal(job)
  const succeeded = job.outcome === "passed"
  const currentStageDef = getStageDefinition(job.currentStage)

  return (
    <AppShell
      title="Analysis in Progress"
      description={`${job.projectName} · Validation job ${job.id}`}
    >
      <div className="mx-auto flex max-w-3xl flex-col gap-6">
        <Card className="glow-primary">
          <CardContent className="flex flex-col gap-4 p-6">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-3">
                <div
                  className={cn(
                    "flex size-11 items-center justify-center rounded-xl",
                    terminal && !succeeded ? "bg-destructive/12 text-destructive" : "bg-primary/12 text-primary"
                  )}
                >
                  {terminal ? (
                    succeeded ? <CheckCircle2 className="size-5.5" /> : <XCircle className="size-5.5" />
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
                        : job.outcome === "cancelled"
                          ? "Validation cancelled"
                          : "Validation failed"}
                  </span>
                  <span className="text-xs text-muted-foreground">
                    {!terminal ? "Validation pipeline running" : succeeded ? "Report generated" : "No report was generated"}
                  </span>
                </div>
              </div>
              <span className="text-2xl font-semibold tabular-nums text-foreground">
                {overallProgress}%
              </span>
            </div>
            <Progress value={overallProgress} />
          </CardContent>
        </Card>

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

        <Card className="border-accent/20 bg-accent/4">
          <CardContent className="flex items-center gap-3 p-4">
            <Sparkles className="size-4.5 shrink-0 text-accent" />
            <p className="text-sm text-muted-foreground">
              Once profiling completes, AIRS will generate AI-written explanations for every
              engineering finding — the score itself is always calculated from measured metrics.
            </p>
          </CardContent>
        </Card>

        <div className="flex justify-end">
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
