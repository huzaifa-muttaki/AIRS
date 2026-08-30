/**
 * Mirrors `ProjectProfileOut` (`app/schemas/project_profile.py`) — the
 * "Project Understanding" layer's output. Evidence-based: every field
 * is `null`/`false` rather than a guessed value when the detector
 * couldn't back it with a real file/content match. See
 * app/analysis/profile/detector.py.
 */
import type { ComponentRole } from "@/types/deploymentValidation"

export type ProjectType =
  | "web_application"
  | "web_api"
  | "cli_application"
  | "background_worker"
  | "library_package"
  | "containerized_service"
  // 2+ meaningfully distinct components detected (see ProjectComponent)
  // — the project-level rollup fields below are left null in this case
  // since a single value would misrepresent it; ProjectProfile.components
  // carries the real per-component detail. See app/models/enums.py.
  | "full_stack"
  | "unknown"

export type DetectionConfidence = "high" | "medium" | "low"

export interface EvidenceItem {
  property: string
  value: string | null
  confidence: DetectionConfidence
  evidence: string[]
}

/** Mirrors `ProjectComponentOut` — one detected component of a project
 * (e.g. "the frontend" or "the backend" of a full-stack upload). A
 * single-component project still has exactly one of these. */
export interface ProjectComponent {
  id: string
  role: ComponentRole
  rootPath: string
  primaryLanguage: string | null
  detectedLanguages: string[]
  framework: string | null
  projectType: ProjectType
  entryPoint: string | null
  dependencyManifest: string | null
  testFramework: string | null
  buildSystem: string | null
  packageManager: string | null
  /** The command AIRS would use to start this as a service — a Procfile
   * web line, a package.json start script, or `python`/`node <entry>`.
   * null when no evidence-backed start command exists. */
  startCommand: string | null
}

export interface ProjectProfile {
  projectId: string
  primaryLanguage: string | null
  detectedLanguages: string[]
  framework: string | null
  projectType: ProjectType
  entryPoint: string | null
  dependencyManifest: string | null
  testFramework: string | null
  buildSystem: string | null
  packageManager: string | null
  dockerDetected: boolean
  deploymentConfigDetected: boolean
  environmentVariablesDetected: boolean
  detectionConfidence: DetectionConfidence
  components: ProjectComponent[]
  evidence: EvidenceItem[]
  detectorVersion: string
  updatedAt: string
}

/** Human-readable label for the small set of supported project types —
 * kept next to the type union so the UI never has to invent copy for a
 * value the backend didn't actually return. */
export const PROJECT_TYPE_LABELS: Record<ProjectType, string> = {
  web_application: "Web Application",
  web_api: "Web API",
  cli_application: "CLI Application",
  background_worker: "Background Worker",
  library_package: "Library / Package",
  containerized_service: "Containerized Service",
  full_stack: "Full-Stack",
  unknown: "Unknown",
}
