/**
 * The validation pipeline, in order. This exact list drives both the
 * timeline UI and progress math — see `src/config/pipeline.ts`.
 */
export type PipelineStage =
  | "uploaded"
  | "queued"
  | "static_analysis"
  | "dependency_validation"
  | "sandbox_execution"
  | "runtime_analysis"
  | "scoring"
  | "completed"
  | "report_generated"

export type StageStatus = "pending" | "in_progress" | "completed" | "failed"

export type JobOutcome = "passed" | "failed" | "cancelled" | null

export interface StageEvent {
  stage: PipelineStage
  status: StageStatus
  startedAt?: string
  completedAt?: string
  detail?: string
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

export const TERMINAL_STAGES: PipelineStage[] = ["completed", "report_generated"]

export function isJobTerminal(job: Pick<ValidationJob, "currentStage" | "outcome">): boolean {
  return TERMINAL_STAGES.includes(job.currentStage) || job.outcome !== null
}
