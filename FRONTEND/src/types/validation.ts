/**
 * The validation pipeline, in order. Matches `app/models/enums.py`'s
 * `PipelineStage` on the backend exactly (11 values) — `created` and
 * `completed` are job-level bookends with no timeline entry of their
 * own; see `src/config/pipeline.ts` for the 9 tracked stages that do.
 */
export type PipelineStage =
  | "created"
  | "queued"
  | "static_analysis"
  | "dependency_validation"
  | "sandbox_execution"
  | "runtime_analysis"
  | "signal_aggregation"
  | "deployment_assessment"
  | "ai_explanation"
  | "report_generated"
  | "completed"

export type StageStatus = "pending" | "in_progress" | "completed" | "failed"

export type JobOutcome = "passed" | "failed" | "cancelled" | null

export interface StageEvent {
  stage: PipelineStage
  status: StageStatus
  startedAt?: string
  completedAt?: string
  detail?: string | null
  /** Failure reason, present when status is "failed". */
  error?: string | null
}

/** One run of the validation pipeline against a project. */
export interface ValidationJob {
  id: string
  projectId: string
  projectName: string
  currentStage: PipelineStage
  outcome: JobOutcome
  stages: StageEvent[]
  startedAt: string
  completedAt: string | null
  reportId: string | null
}

export const TERMINAL_STAGES: PipelineStage[] = ["completed"]

export function isJobTerminal(job: Pick<ValidationJob, "currentStage" | "outcome">): boolean {
  return TERMINAL_STAGES.includes(job.currentStage) || job.outcome !== null
}
