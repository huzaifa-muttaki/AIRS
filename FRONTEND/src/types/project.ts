import type { RiskLevel, ValidationVerdict } from "@/types/common"
import type { PipelineStage } from "@/types/validation"

/**
 * A project is metadata only. Pipeline status lives on `ValidationJob`;
 * scores/findings live on `ValidationReport`. This keeps "what is this
 * project" separate from "what happened in its last run" — the backend
 * will almost certainly model these as separate tables/endpoints too.
 */
export interface Project {
  id: string
  name: string
  description: string
  repository: string
  language: string
  framework: string
  techStack: string[]
  linesOfCode: number
  createdAt: string

  /** Pointers to the most recent pipeline run, if any has been started. */
  latestJobId: string | null
  latestJobStage: PipelineStage | null
  latestReportId: string | null

  /** Denormalized from the latest report, for list/table views. Null until first report. */
  deploymentConfidence: number | null
  latestValidationStatus: ValidationVerdict | null
  cloudCostRisk: RiskLevel | null
  lastValidatedAt: string | null
}

export interface UploadProjectInput {
  name: string
  source: "zip" | "github"
  sourceRef: string
  /** The actual archive, required when `source === "zip"`. */
  file?: File
}

/**
 * A coarse, display-only status derived from `latestJobStage` — table/
 * badge views don't need the full pipeline granularity. See
 * `getProjectDisplayStatus` in `lib/project.ts`.
 */
export type ProjectStatus = "Analyzed" | "Analyzing" | "Queued" | "Failed"

