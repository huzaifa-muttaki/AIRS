import type { PipelineStage } from "@/types/validation"

export interface PipelineStageDefinition {
  stage: PipelineStage
  title: string
  description: string
  /** How long the mock pipeline spends in this stage before advancing. */
  mockDurationMs: number
}

/**
 * Single source of truth for the validation pipeline: order, display
 * copy, and (for the mock backend only) how long each stage takes. The
 * timeline UI and the mock job-progression logic both read this array —
 * add a stage here and both update automatically.
 */
export const PIPELINE_STAGES: PipelineStageDefinition[] = [
  {
    stage: "uploaded",
    title: "Project Validation",
    description: "Verifying project structure, manifest files, and entry points",
    mockDurationMs: 4000,
  },
  {
    stage: "static_analysis",
    title: "Static Code Analysis",
    description: "Scanning source for security issues, complexity, and code smells",
    mockDurationMs: 6000,
  },
  {
    stage: "dependency_validation",
    title: "Dependency Validation",
    description: "Resolving the dependency graph and checking for known vulnerabilities",
    mockDurationMs: 5000,
  },
  {
    stage: "sandbox_execution",
    title: "Sandbox Execution",
    description: "Building the container image and deploying to an isolated sandbox",
    mockDurationMs: 6000,
  },
  {
    stage: "runtime_analysis",
    title: "Runtime Monitoring",
    description: "Executing load tests while capturing CPU, memory, and latency",
    mockDurationMs: 6000,
  },
  {
    stage: "scoring",
    title: "Engineering Signal Aggregation",
    description: "Aggregating engineering metrics into a deployment confidence score",
    mockDurationMs: 4000,
  },
]

export const PIPELINE_STAGE_ORDER: PipelineStage[] = PIPELINE_STAGES.map((s) => s.stage)

export function stageIndex(stage: PipelineStage): number {
  return PIPELINE_STAGE_ORDER.indexOf(stage)
}

export function getStageDefinition(stage: PipelineStage): PipelineStageDefinition | undefined {
  return PIPELINE_STAGES.find((s) => s.stage === stage)
}
