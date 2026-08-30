import { describe, expect, it, vi } from "vitest"
import { screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"

import AnalysisProgress from "./AnalysisProgress"
import { renderWithProviders } from "@/test/utils"
import type { ValidationJob, StageEvent } from "@/types/validation"

const useValidationJob = vi.fn()
const cancelMutate = vi.fn()

vi.mock("@/hooks/queries/useValidationJob", () => ({
  useValidationJob: () => useValidationJob(),
  useCancelValidation: () => ({ mutate: cancelMutate, isPending: false, isError: false }),
}))
vi.mock("@/context/AuthContext", () => ({
  useAuth: () => ({ user: { name: "T", email: "t@x.com", initials: "T" }, logout: vi.fn(), isAuthenticated: true }),
}))
vi.mock("react-router-dom", async (orig) => ({
  ...(await orig<typeof import("react-router-dom")>()),
  useParams: () => ({ jobId: "job-1" }),
  useNavigate: () => vi.fn(),
}))

function stage(name: StageEvent["stage"], status: StageEvent["status"], extra: Partial<StageEvent> = {}): StageEvent {
  return { stage: name, status, ...extra }
}

function job(over: Partial<ValidationJob> = {}): ValidationJob {
  return {
    id: "job-1",
    projectId: "p1",
    projectName: "demo",
    currentStage: "static_analysis",
    outcome: null,
    stages: [stage("queued", "completed"), stage("static_analysis", "in_progress")],
    startedAt: new Date().toISOString(),
    completedAt: null,
    reportId: null,
    ...over,
  }
}

describe("AnalysisProgress", () => {
  it("while running: shows a Cancel button and a real percentage, no fake 100%", async () => {
    useValidationJob.mockReturnValue({ data: job(), isPending: false, isError: false })
    renderWithProviders(<AnalysisProgress />)
    const cancel = screen.getByRole("button", { name: /cancel/i })
    await userEvent.click(cancel)
    expect(cancelMutate).toHaveBeenCalled()
    expect(screen.queryByText("100%")).toBeNull()
  })

  it("on a failed run: names the failed stage and shows its error", () => {
    useValidationJob.mockReturnValue({
      data: job({
        outcome: "failed",
        currentStage: "sandbox_execution",
        completedAt: new Date().toISOString(),
        stages: [
          stage("queued", "completed"),
          stage("static_analysis", "completed"),
          stage("sandbox_execution", "failed", { error: "boom in the sandbox" }),
        ],
      }),
      isPending: false,
      isError: false,
    })
    renderWithProviders(<AnalysisProgress />)
    expect(screen.getByText(/Stopped at:/i)).toBeInTheDocument()
    expect(screen.getByText("boom in the sandbox")).toBeInTheDocument()
    expect(screen.getByRole("button", { name: /No report available/i })).toBeDisabled()
  })

  it("on success: enables View Report", () => {
    useValidationJob.mockReturnValue({
      data: job({ outcome: "passed", currentStage: "completed", reportId: "r1", completedAt: new Date().toISOString() }),
      isPending: false,
      isError: false,
    })
    renderWithProviders(<AnalysisProgress />)
    expect(screen.getByRole("button", { name: /View Report/i })).toBeEnabled()
    expect(screen.queryByRole("button", { name: /^cancel$/i })).toBeNull()
  })

  it("shows an error state (not a frozen bar) when the job query errors", () => {
    useValidationJob.mockReturnValue({
      data: undefined,
      isPending: false,
      isError: true,
      error: new Error("Validation job not found"),
      refetch: vi.fn(),
    })
    renderWithProviders(<AnalysisProgress />)
    expect(screen.getByText("Validation job not found")).toBeInTheDocument()
  })
})
