import { describe, expect, it } from "vitest"
import { render, screen } from "@testing-library/react"

import { ReadinessScoreCard } from "./ReadinessScoreCard"
import type { ReadinessScore } from "@/types/deploymentValidation"

function rs(over: Partial<ReadinessScore> = {}): ReadinessScore {
  return {
    modelVersion: "rs-1",
    score: 92,
    state: "scored",
    reason: "Weighted over 5 measured dimension(s); 88% evidence coverage.",
    evidenceCoverage: 88,
    dimensions: [
      { key: "build", label: "Build Health", weight: 0.2, value: 100, state: "measured", detail: "Build outcomes.", inputs: [] },
      { key: "runtime", label: "Runtime Health", weight: 0.25, value: 100, state: "measured", detail: "Starts and answers.", inputs: [] },
      { key: "security", label: "Security", weight: 0.2, value: null, state: "insufficient_evidence", detail: "No analyzer for this stack.", inputs: [] },
      { key: "testing", label: "Testing", weight: 0.1, value: null, state: "not_applicable", detail: "No test suite.", inputs: [] },
    ],
    ...over,
  }
}

describe("ReadinessScoreCard", () => {
  it("shows the score, coverage and per-dimension breakdown", () => {
    render(<ReadinessScoreCard readiness={rs()} />)
    expect(screen.getByText("92")).toBeInTheDocument()
    expect(screen.getByText(/Evidence coverage: 88%/)).toBeInTheDocument()
    expect(screen.getByText("Build Health")).toBeInTheDocument()
    expect(screen.getByText("Security")).toBeInTheDocument()
  })

  it("shows an insufficient dimension as 'not assessed', never as a pass", () => {
    render(<ReadinessScoreCard readiness={rs()} />)
    const securityRow = screen.getByText("Security").closest("div")?.parentElement
    expect(securityRow?.textContent).toMatch(/not assessed/i)
    expect(securityRow?.textContent).not.toMatch(/\b100\b/)
  })

  it("renders 'Insufficient evidence' instead of a number when the model could not score", () => {
    render(
      <ReadinessScoreCard
        readiness={rs({ score: null, state: "insufficient_evidence", reason: "Build Health could not be assessed.", evidenceCoverage: 30 })}
      />,
    )
    expect(screen.getByText(/Insufficient evidence/i)).toBeInTheDocument()
    expect(screen.getByText(/Build Health could not be assessed\./)).toBeInTheDocument()
    expect(screen.queryByText("/100")).toBeNull()
  })

  it("falls back for a pre-Milestone-4 report with no readiness payload", () => {
    render(<ReadinessScoreCard readiness={null} legacyScore={74} />)
    expect(screen.getByText(/Legacy weighted score: 74\/100/)).toBeInTheDocument()
  })

  it("says 'not computed' when there is neither a readiness payload nor a legacy score", () => {
    render(<ReadinessScoreCard readiness={null} legacyScore={null} />)
    expect(screen.getByText(/Not computed for this report\./)).toBeInTheDocument()
  })
})
