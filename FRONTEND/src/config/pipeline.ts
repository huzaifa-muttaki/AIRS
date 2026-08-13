import type { PipelineStage } from "@/types/validation"

export interface PipelineStageDefinition {
  stage: PipelineStage
  title: string
  description: string
}

/**
 * Single source of truth for the validation pipeline timeline: order and
 * display copy. A 1:1, same-order mapping of the backend's real tracked
 * stages (`TRACKABLE_STAGES` in `app/services/validation_job_service.py`
 * — the exact 9 entries every `ValidationJobOut.stages` array contains).
 * `created` and `completed` are job-level bookends with no stage row of
 * their own, so they aren't timeline entries.
 */
export const PIPELINE_STAGES: PipelineStageDefinition[] = [
  {
    stage: "queued",
    title: "Queued",
    description: "Validation job created, waiting for a worker to pick it up",
  },
  {
    stage: "static_analysis",
    title: "Static Code Analysis",
    description: "Scanning source for security issues, complexity, and code smells",
  },
  {
    stage: "dependency_validation",
    title: "Dependency Validation",
    description: "Resolving the dependency graph and checking for known vulnerabilities",
  },
  {
    stage: "sandbox_execution",
    title: "Sandbox Execution",
    description: "Building the container image and deploying to an isolated sandbox",
  },
  {
    stage: "runtime_analysis",
    title: "Runtime Monitoring",
    description: "Executing load tests while capturing CPU, memory, and latency",
  },
  {
    stage: "signal_aggregation",
    title: "Signal Aggregation",
    description: "Aggregating engineering metrics measured by the earlier stages",
  },
  {
    stage: "deployment_assessment",
    title: "Deployment Assessment",
    description: "Applying gates and thresholds to derive a deployment confidence score",
  },
  {
    stage: "ai_explanation",
    title: "AI Explanation",
    description: "Generating a plain-language explanation of the measured results",
  },
  {
    stage: "report_generated",
    title: "Report Generation",
    description: "Assembling the final validation report",
  },
]

export const PIPELINE_STAGE_ORDER: PipelineStage[] = PIPELINE_STAGES.map((s) => s.stage)

export function stageIndex(stage: PipelineStage): number {
  return PIPELINE_STAGE_ORDER.indexOf(stage)
}

export function getStageDefinition(stage: PipelineStage): PipelineStageDefinition | undefined {
  return PIPELINE_STAGES.find((s) => s.stage === stage)
}
