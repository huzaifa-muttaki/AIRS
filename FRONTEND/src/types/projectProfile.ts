/**
 * Mirrors `ProjectProfileOut` (`app/schemas/project_profile.py`) — the
 * "Project Understanding" layer's output. Evidence-based: every field
 * is `null`/`false` rather than a guessed value when the detector
 * couldn't back it with a real file/content match. See
 * app/analysis/profile/detector.py.
 */
export type ProjectType =
  | "web_application"
  | "web_api"
  | "cli_application"
  | "background_worker"
  | "library_package"
  | "containerized_service"
  | "unknown"

export type DetectionConfidence = "high" | "medium" | "low"

export interface EvidenceItem {
  property: string
  value: string | null
  confidence: DetectionConfidence
  evidence: string[]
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
  unknown: "Unknown",
}
