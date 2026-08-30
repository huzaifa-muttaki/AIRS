import { CHECK_ID_LABELS, COMPONENT_ROLE_LABELS, type ValidationCheck } from "@/types/deploymentValidation"

/**
 * Deterministic "what to fix next" text derived from a check's actual
 * status/checkId — never AI-generated, never shown for a check that
 * passed or genuinely doesn't apply. Every branch here corresponds to
 * a real backend-reported outcome (app/analysis/deployment/checks/*.py);
 * the fallback still only fires for FAIL/blocking-NOT_ASSESSED checks
 * and always quotes the check's own real summary, so nothing here can
 * describe evidence that wasn't actually collected.
 */
export function getRecommendation(check: ValidationCheck): string | null {
  const { checkId, status, summary } = check

  if (status === "pass" || status === "not_applicable") return null
  // A non-blocking NOT_ASSESSED (e.g. environment configuration) still
  // gets a recommendation — it's a real gap even though it doesn't
  // block the verdict.

  switch (checkId) {
    case "structure.entry_point":
      return "The detected entry point no longer exists in the uploaded project. Verify the file path is correct."
    case "dependencies.install":
      return status === "fail"
        ? "Dependency installation failed. Review the install command output below and fix the dependency issue."
        : `AIRS could not install dependencies for this project. ${summary}`
    case "build.build":
      return status === "fail"
        ? "The build failed. Review the build output below and fix the build issue before deploying."
        : `AIRS could not run a build for this project. ${summary}`
    case "tests.execution":
      return status === "fail"
        ? "Test execution failed. Fix the failing tests before deployment."
        : `AIRS could not run this project's tests. ${summary}`
    case "startup.startup":
      return status === "fail"
        ? "The application failed to start. Review the startup evidence below for the crash or startup error."
        : `AIRS could not verify application startup. ${summary}`
    case "health.health_check":
      return status === "fail"
        ? "The application started but did not respond correctly. Review the health-check evidence below."
        : `AIRS could not verify a health/smoke response. ${summary}`
    case "docker.build":
      return status === "fail"
        ? "The Docker image failed to build. Review the Dockerfile and build output below."
        : `AIRS could not build a Docker image for this project. ${summary}`
    case "docker.container_startup":
      return status === "fail"
        ? "Docker startup failed. Review the container logs for the startup error below."
        : `AIRS could not verify container startup. ${summary}`
    case "security.static":
      return "Static security analysis found findings worth reviewing before deployment. See the Score Breakdown and Recommendations below for details."
    case "configuration.environment":
      return "Environment configuration could not be assessed. Review the production environment variables required by this project."
    default:
      // Any future check_id this list hasn't been updated for yet —
      // still grounded in the real summary, never invented.
      return `${CHECK_ID_LABELS[checkId] ?? checkId}: ${summary}`
  }
}

export interface DeploymentRecommendation {
  checkId: string
  // Same nullable semantics as ValidationCheck.componentId — null for a
  // project-wide check. Carried through so the caller can build a React
  // key that's actually unique for multi-component projects (two
  // components can produce the same checkId).
  componentId: string | null
  label: string
  text: string
  blocking: boolean
}

/** Blocking issues first — those are what's actually keeping the
 * project from being deployable. */
export function getDeploymentRecommendations(checks: ValidationCheck[]): DeploymentRecommendation[] {
  return checks
    .map((check) => {
      const text = getRecommendation(check)
      if (!text) return null
      const baseLabel = CHECK_ID_LABELS[check.checkId] ?? check.checkId
      // Disambiguate multi-component recommendations — e.g. two
      // "Entry Point" gaps (one per component) read as a duplicate
      // without knowing which component each is actually about.
      const label = check.componentRole ? `${baseLabel} (${COMPONENT_ROLE_LABELS[check.componentRole]})` : baseLabel
      return { checkId: check.checkId, componentId: check.componentId, label, text, blocking: check.blocking }
    })
    .filter((r): r is DeploymentRecommendation => r !== null)
    .sort((a, b) => Number(b.blocking) - Number(a.blocking))
}
