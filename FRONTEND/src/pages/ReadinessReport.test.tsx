import { describe, expect, it, vi } from "vitest"
import { screen } from "@testing-library/react"

import ReadinessReport from "./ReadinessReport"
import { renderWithProviders } from "@/test/utils"
import type { ValidationReport } from "@/types/report"
import type { ValidationMatrix } from "@/types/deploymentValidation"
import type { DeploymentReadinessResult } from "@/hooks/queries/useDeploymentReadiness"

const useReportByProject = vi.fn()
const useDeploymentReadinessByJob = vi.fn()

vi.mock("@/hooks/queries/useReport", () => ({ useReportByProject: () => useReportByProject() }))
vi.mock("@/hooks/queries/useProjectProfile", () => ({ useProjectProfile: () => ({ data: undefined }) }))
vi.mock("@/hooks/queries/useDeploymentReadiness", () => ({
  useDeploymentReadinessByJob: () => useDeploymentReadinessByJob(),
}))
vi.mock("@/hooks/queries/useValidationJob", () => ({
  useRerunValidation: () => ({ mutate: vi.fn(), isPending: false, isError: false }),
}))
vi.mock("@/context/AuthContext", () => ({
  useAuth: () => ({ user: { name: "T", email: "t@x.com", initials: "T" }, logout: vi.fn(), isAuthenticated: true }),
}))
vi.mock("react-router-dom", async (orig) => ({
  ...(await orig<typeof import("react-router-dom")>()),
  useSearchParams: () => [new URLSearchParams("project=p1"), vi.fn()],
  useNavigate: () => vi.fn(),
}))

function report(over: Partial<ValidationReport["signals"]> = {}): ValidationReport {
  return {
    id: "r1",
    projectId: "p1",
    jobId: "j1",
    generatedAt: new Date().toISOString(),
    linesAnalyzed: 100,
    cloudCostRisk: "Low",
    scoreDeltaSinceLastRun: 0,
    signals: {
      deploymentConfidence: 82,
      validationStatus: "Ready for Staging",
      runtimeStability: 90,
      architectureHealth: 80,
      dependencyHealth: 88,
      securityScore: 79,
      maintainability: 75,
      resourceEfficiency: 70,
      technicalDebtScore: 72,
      criticalFindingsCount: 0,
      humanAttentionRequiredCount: 1,
      ...over,
    },
    staticAnalysis: null,
    dependencies: null,
    runtimeAnalysis: null,
    recommendations: [],
    aiExplanation: null,
  }
}

function matrix(verdict: ValidationMatrix["verdict"], reason = "why"): ValidationMatrix {
  const buildStatus =
    verdict === "not_ready" ? "fail" : verdict === "insufficient_evidence" ? "not_assessed" : "pass"
  return {
    jobId: "j1",
    projectId: "p1",
    verdict,
    verdictReason: reason,
    engineVersion: "v2",
    checks: [
      {
        checkId: "build.build",
        category: "build",
        status: buildStatus,
        applicable: true,
        blocking: true,
        summary:
          buildStatus === "fail"
            ? "Build failed (exit 1)."
            : buildStatus === "not_assessed"
              ? "Build could not be assessed."
              : "Build completed.",
        evidence: {},
        startedAt: "x",
        completedAt: "x",
        durationMs: 10,
        componentId: null,
        componentRole: null,
        componentLanguage: null,
      },
    ],
    createdAt: new Date().toISOString(),
    readiness: {
      modelVersion: "rs-1",
      score: verdict === "insufficient_evidence" ? null : 88,
      state: verdict === "insufficient_evidence" ? "insufficient_evidence" : "scored",
      reason: verdict === "insufficient_evidence" ? "Build Health could not be assessed." : "88% coverage.",
      evidenceCoverage: verdict === "insufficient_evidence" ? 40 : 88,
      dimensions: [
        {
          key: "build",
          label: "Build Health",
          weight: 0.2,
          value: verdict === "not_ready" ? 0 : verdict === "insufficient_evidence" ? null : 100,
          state: verdict === "insufficient_evidence" ? "insufficient_evidence" : "measured",
          detail: "Build outcome.",
          inputs: [],
        },
      ],
    },
  }
}

/** Default: matrix present, not polling. Override per test. */
function readiness(over: Partial<DeploymentReadinessResult> = {}): DeploymentReadinessResult {
  return { matrix: null, isValidating: false, isSlow: false, hasGivenUp: false, ...over }
}

describe("ReadinessReport", () => {
  it("leads with the evidence-based deployment verdict (fast READY result)", () => {
    useReportByProject.mockReturnValue({ data: report(), isPending: false, isError: false })
    useDeploymentReadinessByJob.mockReturnValue(
      readiness({ matrix: matrix("ready", "All applicable checks passed.") }),
    )
    renderWithProviders(<ReadinessReport />)
    expect(screen.getByRole("heading", { name: "Deployment Readiness Report" })).toBeInTheDocument()
    expect(screen.getAllByText("All applicable checks passed.").length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText("Ready").length).toBeGreaterThan(0)
    // The language-neutral readiness score is present and framed as not the verdict.
    expect(screen.getAllByText(/Software Readiness Score/i).length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText(/does not gate deployment/i).length).toBeGreaterThanOrEqual(1)
  })

  it("shows blocking failures prominently for NOT_READY", () => {
    useReportByProject.mockReturnValue({ data: report(), isPending: false, isError: false })
    useDeploymentReadinessByJob.mockReturnValue(
      readiness({ matrix: matrix("not_ready", "Blocking check(s) failed: build.build.") }),
    )
    renderWithProviders(<ReadinessReport />)
    expect(screen.getByText(/Blocking — must fix before deploying/i)).toBeInTheDocument()
    // Appears both in the blocking-failures list and in the per-check matrix row.
    expect(screen.getAllByText("Build failed (exit 1).").length).toBeGreaterThanOrEqual(1)
  })

  it("renders an insufficient-evidence readiness score without ever reading as a deployment failure", () => {
    useReportByProject.mockReturnValue({
      data: report({ deploymentConfidence: null, validationStatus: "Insufficient Evidence" }),
      isPending: false,
      isError: false,
    })
    useDeploymentReadinessByJob.mockReturnValue(
      readiness({ matrix: matrix("insufficient_evidence", "Required check(s) could not be assessed.") }),
    )
    renderWithProviders(<ReadinessReport />)
    expect(screen.getAllByText(/Insufficient evidence/i).length).toBeGreaterThanOrEqual(1)
    // the score card explains itself and stays separate from the verdict
    expect(screen.getByText(/Build Health could not be assessed\./i)).toBeInTheDocument()
  })

  it("shows an assessing state while the matrix is still being computed", () => {
    useReportByProject.mockReturnValue({ data: report(), isPending: false, isError: false })
    useDeploymentReadinessByJob.mockReturnValue(readiness({ isValidating: true }))
    renderWithProviders(<ReadinessReport />)
    expect(screen.getByText(/Assessing…/i)).toBeInTheDocument()
  })

  it("shows a 'still running, this can take several minutes' state for a slow run — never 'did not finish'", () => {
    useReportByProject.mockReturnValue({ data: report(), isPending: false, isError: false })
    useDeploymentReadinessByJob.mockReturnValue(readiness({ isValidating: true, isSlow: true }))
    renderWithProviders(<ReadinessReport />)
    expect(screen.getByText(/Still validating…/i)).toBeInTheDocument()
    expect(screen.getAllByText(/take several minutes/i).length).toBeGreaterThanOrEqual(1)
    expect(screen.queryByText(/did not finish/i)).not.toBeInTheDocument()
    expect(screen.queryByText(/Could not be determined/i)).not.toBeInTheDocument()
  })

  it("a slow run that eventually returns READY shows the real verdict once the matrix arrives", () => {
    useReportByProject.mockReturnValue({ data: report(), isPending: false, isError: false })
    useDeploymentReadinessByJob.mockReturnValue(readiness({ isValidating: true, isSlow: true }))
    const { rerender } = renderWithProviders(<ReadinessReport />)
    expect(screen.getByText(/Still validating…/i)).toBeInTheDocument()

    useDeploymentReadinessByJob.mockReturnValue(
      readiness({ matrix: matrix("ready", "All applicable checks passed.") }),
    )
    rerender(<ReadinessReport />)
    expect(screen.getAllByText("Ready").length).toBeGreaterThan(0)
    expect(screen.queryByText(/Still validating…/i)).not.toBeInTheDocument()
  })

  it("a slow run that eventually returns NOT_READY shows the real blocking failure once the matrix arrives", () => {
    useReportByProject.mockReturnValue({ data: report(), isPending: false, isError: false })
    useDeploymentReadinessByJob.mockReturnValue(readiness({ isValidating: true, isSlow: true }))
    const { rerender } = renderWithProviders(<ReadinessReport />)
    expect(screen.getByText(/Still validating…/i)).toBeInTheDocument()

    useDeploymentReadinessByJob.mockReturnValue(
      readiness({ matrix: matrix("not_ready", "Blocking check(s) failed: build.build.") }),
    )
    rerender(<ReadinessReport />)
    expect(screen.getByText(/Blocking — must fix before deploying/i)).toBeInTheDocument()
    expect(screen.getAllByText("Build failed (exit 1).").length).toBeGreaterThanOrEqual(1)
  })

  it("only shows 'did not finish / re-run' after the genuine overall timeout", () => {
    useReportByProject.mockReturnValue({ data: report(), isPending: false, isError: false })
    useDeploymentReadinessByJob.mockReturnValue(readiness({ hasGivenUp: true }))
    renderWithProviders(<ReadinessReport />)
    expect(screen.getByText(/Could not be determined/i)).toBeInTheDocument()
    expect(screen.getByText(/did not finish within the expected time/i)).toBeInTheDocument()
  })

  it("shows INSUFFICIENT_EVIDENCE verbatim from the backend matrix, without overriding it", () => {
    useReportByProject.mockReturnValue({ data: report(), isPending: false, isError: false })
    useDeploymentReadinessByJob.mockReturnValue(
      readiness({ matrix: matrix("insufficient_evidence", "Required check(s) could not be assessed.") }),
    )
    renderWithProviders(<ReadinessReport />)
    expect(screen.getAllByText("Insufficient Evidence").length).toBeGreaterThan(0)
    expect(screen.getAllByText(/Required check\(s\) could not be assessed\./i).length).toBeGreaterThanOrEqual(1)
  })
})
