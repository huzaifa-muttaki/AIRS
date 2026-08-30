import { describe, expect, it } from "vitest"
import { render, screen } from "@testing-library/react"

import { StaticAnalysisCard } from "./StaticAnalysisCard"
import type { StaticAnalysisSummary } from "@/types/report"

function summary(over: Partial<StaticAnalysisSummary> = {}): StaticAnalysisSummary {
  return {
    filesScanned: 0,
    criticalFindings: 0,
    highFindings: 0,
    mediumFindings: 0,
    lowFindings: 0,
    coverage: "measured",
    languages: [],
    ...over,
  }
}

describe("StaticAnalysisCard", () => {
  it("renders a per-language block with files, lines and tools when analyzed", () => {
    render(
      <StaticAnalysisCard
        summary={summary({
          languages: [
            {
              language: "JavaScript",
              outcome: "analyzed",
              coverage: "measured",
              filesAnalyzed: 12,
              linesAnalyzed: 340,
              tools: [
                { name: "eslint", status: "ok", configLabel: "AIRS Default", findingCount: 3, error: null },
                { name: "tsc", status: "not_applicable", configLabel: null, findingCount: 0, error: null },
              ],
            },
          ],
        })}
      />,
    )
    expect(screen.getByText("JavaScript Static Analysis")).toBeInTheDocument()
    expect(screen.getByText("12")).toBeInTheDocument()
    expect(screen.getByText("340")).toBeInTheDocument()
    expect(screen.getByText("eslint")).toBeInTheDocument()
    expect(screen.getByText(/AIRS Default/)).toBeInTheDocument()
  })

  it("shows INSUFFICIENT EVIDENCE honestly, never as a pass", () => {
    render(
      <StaticAnalysisCard
        summary={summary({
          coverage: "no_coverage",
          languages: [
            {
              language: "JavaScript",
              outcome: "insufficient_evidence",
              coverage: "no_coverage",
              filesAnalyzed: 8,
              linesAnalyzed: 0,
              tools: [
                { name: "eslint", status: "unavailable", configLabel: "AIRS Default", findingCount: 0, error: "ESLint could not be resolved" },
              ],
            },
          ],
        })}
      />,
    )
    expect(screen.getByText("Insufficient evidence")).toBeInTheDocument()
    expect(screen.getByText(/could not assess this — it is not a pass/i)).toBeInTheDocument()
    expect(screen.queryByText(/Analyzed$/)).toBeNull()
  })

  it("names the unsupported stack explicitly", () => {
    render(
      <StaticAnalysisCard
        summary={summary({
          coverage: "unsupported",
          languages: [
            {
              language: "Go",
              outcome: "unsupported",
              coverage: "unsupported",
              filesAnalyzed: 0,
              linesAnalyzed: 0,
              tools: [],
            },
          ],
        })}
      />,
    )
    expect(screen.getByText("Go Static Analysis")).toBeInTheDocument()
    expect(screen.getByText(/does not currently have a static analyzer/i)).toBeInTheDocument()
  })

  it("does not pretend analysis happened when nothing ran", () => {
    render(<StaticAnalysisCard summary={null} />)
    expect(screen.getByText(/did not run for this project/i)).toBeInTheDocument()
    expect(screen.queryByText(/0 lines analyzed/i)).toBeNull()
  })

  it("renders a Java block with compile + plugin analyzer states", () => {
    render(
      <StaticAnalysisCard
        summary={summary({
          languages: [
            {
              language: "Java",
              outcome: "analyzed",
              coverage: "measured",
              filesAnalyzed: 24,
              linesAnalyzed: 1830,
              tools: [
                { name: "java-compile", status: "ok", configLabel: "mvn compile", findingCount: 0, error: null },
                { name: "checkstyle", status: "not_applicable", configLabel: null, findingCount: 0, error: null },
                { name: "pmd", status: "ok", configLabel: "project config", findingCount: 5, error: null },
                { name: "spotbugs", status: "unavailable", configLabel: null, findingCount: 0, error: "needs compiled bytecode" },
              ],
            },
          ],
        })}
      />,
    )
    expect(screen.getByText("Java Static Analysis")).toBeInTheDocument()
    expect(screen.getByText("24")).toBeInTheDocument()
    expect(screen.getByText("1,830")).toBeInTheDocument()
    expect(screen.getByText("java-compile")).toBeInTheDocument()
    expect(screen.getByText("pmd")).toBeInTheDocument()
    expect(screen.getByText(/project config/)).toBeInTheDocument()
  })
})
