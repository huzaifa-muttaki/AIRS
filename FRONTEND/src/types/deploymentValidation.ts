/**
 * Mirrors `ValidationMatrixOut` (`app/schemas/deployment_validation.py`)
 * — the Deployment Validation Engine's (Phase 2) output. Deliberately
 * NOT a percentage: every check is one of 4 semantically distinct
 * states, and the verdict is evidence-based, computed by
 * app/analysis/deployment/evaluator.py. See
 * app/models/deployment_validation.py for why this is a sibling of
 * ValidationReport, not a replacement for deploymentConfidence.
 */
export type CheckStatus = "pass" | "fail" | "not_applicable" | "not_assessed"

export type CheckCategory =
  | "project_structure"
  | "dependencies"
  | "build"
  | "tests"
  | "application_startup"
  | "health_smoke_test"
  | "container_docker"
  | "security"
  | "configuration"

export type DeploymentReadinessVerdict = "ready" | "conditionally_ready" | "not_ready" | "insufficient_evidence"

export type ComponentRole = "frontend" | "backend" | "infrastructure" | "library" | "unknown"

export interface ValidationCheck {
  checkId: string
  category: CheckCategory
  status: CheckStatus
  applicable: boolean
  blocking: boolean
  /** Real, shown evidence whose state never affects the verdict
   * (e.g. configuration.environment). Advisory implies non-blocking. */
  advisory?: boolean
  summary: string
  evidence: Record<string, unknown>
  startedAt: string
  completedAt: string
  durationMs: number
  // null for project-wide checks (Docker/security/config) not scoped to
  // any one detected component — see ValidationCheckOut in
  // app/schemas/deployment_validation.py.
  componentId: string | null
  componentRole: ComponentRole | null
  componentLanguage: string | null
}

/** Only meaningful for a multi-component (full-stack) project — several
 * checks share the same checkId once per component, so the UI needs a
 * way to tell "Entry Point (backend)" apart from "Entry Point
 * (frontend)" rather than showing two identical rows. */
export const COMPONENT_ROLE_LABELS: Record<ComponentRole, string> = {
  frontend: "Frontend",
  backend: "Backend",
  infrastructure: "Infrastructure",
  library: "Library",
  unknown: "Component",
}

/** Milestone 4 — the language-neutral Software Readiness Score.
 * Mirrors app/analysis/deployment/readiness_score.py. */
export type ReadinessDimensionState = "measured" | "insufficient_evidence" | "not_applicable"

export interface ReadinessDimension {
  key: string
  label: string
  weight: number
  /** 0–100, or null when the dimension has no real evidence. */
  value: number | null
  state: ReadinessDimensionState
  detail: string
  inputs: Array<{ check: string; status: string; contribution: number | null }>
}

export interface ReadinessScore {
  modelVersion: string
  /** 0–100, or null = "insufficient evidence to score". */
  score: number | null
  state: "scored" | "insufficient_evidence"
  reason: string
  /** 0–100 — measured weight / (measured + un-assessed) weight. */
  evidenceCoverage: number
  dimensions: ReadinessDimension[]
}

export interface ValidationMatrix {
  jobId: string
  projectId: string
  verdict: DeploymentReadinessVerdict
  verdictReason: string
  engineVersion: string
  checks: ValidationCheck[]
  createdAt: string
  /** null for matrices produced before Milestone 4. */
  readiness: ReadinessScore | null
}

export const CHECK_CATEGORY_LABELS: Record<CheckCategory, string> = {
  project_structure: "Project Structure",
  dependencies: "Dependencies",
  build: "Build",
  tests: "Tests",
  application_startup: "Application Startup",
  health_smoke_test: "Health Check",
  container_docker: "Docker",
  security: "Security",
  configuration: "Environment",
}

/** One unique, specific name per checkId — deliberately NOT the
 * category label, since several checks share a category
 * (dependencies.manifest/dependencies.install, tests.discovery/
 * tests.execution, docker.build/docker.container_startup) and showing
 * the category twice in a row reads as a duplicate row rather than two
 * distinct checks. Falls back to the raw checkId for any future check
 * this map hasn't been updated for yet, rather than showing nothing. */
export const CHECK_ID_LABELS: Record<string, string> = {
  "structure.entry_point": "Entry Point",
  "structure.static_assets": "Static Assets",
  "dependencies.manifest": "Dependency Manifest",
  "dependencies.install": "Dependency Installation",
  "dependencies.vulnerabilities": "Dependency Vulnerabilities",
  "build.build": "Build",
  "build.typecheck": "Type Check",
  "build.runtime_toolchain": "Runtime Toolchain",
  "tests.discovery": "Test Discovery",
  "tests.execution": "Test Execution",
  "startup.startup": "Application Startup",
  "health.health_check": "Health Check",
  "docker.build": "Docker Image Build",
  "docker.container_startup": "Docker Container Startup",
  "security.static": "Static Security Analysis",
  "configuration.environment": "Environment Configuration",
}

export const DEPLOYMENT_VERDICT_LABELS: Record<DeploymentReadinessVerdict, string> = {
  ready: "Ready",
  conditionally_ready: "Conditionally Ready",
  not_ready: "Not Ready",
  insufficient_evidence: "Insufficient Evidence",
}

/** Shown under the verdict badge — the plain-language meaning of each
 * state, since "Conditionally Ready" / "Insufficient Evidence" aren't
 * self-explanatory to a first-time user. */
export const DEPLOYMENT_VERDICT_DESCRIPTIONS: Record<DeploymentReadinessVerdict, string> = {
  ready: "All required checks passed. AIRS found no blocking issues based on the evidence it collected.",
  conditionally_ready:
    "No blocking failures, but AIRS found gaps that weren't checked or didn't pass. Review them before deploying.",
  not_ready: "One or more required checks failed. AIRS found concrete evidence this project is not ready to deploy.",
  insufficient_evidence:
    "AIRS could not safely determine deployability — a required check couldn't be assessed, not that the project failed.",
}
