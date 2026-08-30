import { describe, expect, it } from "vitest"
import { render, screen } from "@testing-library/react"

import { DependencyAnalysisCard } from "./DependencyAnalysisCard"
import type { DependencyEcosystem, DependencySummary } from "@/types/report"

function eco(over: Partial<DependencyEcosystem> = {}): DependencyEcosystem {
  return {
    ecosystem: "PyPI",
    outcome: "analyzed",
    scanner: "osv.dev",
    scannerStatus: "ok",
    sourceFile: "requirements.txt",
    lockfileUsed: false,
    packageCount: 10,
    vulnerable: 0,
    severityCounts: { critical: 0, high: 0, medium: 0, low: 0 },
    detail: "",
    componentRole: null,
    componentLanguage: "Python",
    ...over,
  }
}

function summary(ecosystems: DependencyEcosystem[]): DependencySummary {
  return { totalDependencies: 0, outdated: 0, vulnerable: 0, unmaintained: 0, coverage: "measured", ecosystems }
}

describe("DependencyAnalysisCard", () => {
  it("shows a clean analyzed scan with package count and the 'ran, found nothing' note", () => {
    render(<DependencyAnalysisCard summary={summary([eco({ packageCount: 42 })])} />)
    expect(screen.getByText("Analyzed")).toBeInTheDocument()
    expect(screen.getByText("42")).toBeInTheDocument()
    expect(screen.getByText(/scanner ran and found nothing/i)).toBeInTheDocument()
  })

  it("shows vulnerability severity breakdown when the scan found matches", () => {
    render(
      <DependencyAnalysisCard
        summary={summary([
          eco({ vulnerable: 3, severityCounts: { critical: 1, high: 2, medium: 0, low: 0 } }),
        ])}
      />,
    )
    expect(screen.getByText("1 critical")).toBeInTheDocument()
    expect(screen.getByText("2 high")).toBeInTheDocument()
  })

  it("shows UNAVAILABLE honestly, never as a pass", () => {
    render(
      <DependencyAnalysisCard
        summary={summary([
          eco({ outcome: "unavailable", packageCount: 0, detail: "OSV.dev could not be reached (ConnectTimeout)." }),
        ])}
      />,
    )
    expect(screen.getByText("Unavailable")).toBeInTheDocument()
    expect(screen.getByText(/this is not a pass/i)).toBeInTheDocument()
    expect(screen.getByText(/could not be reached/i)).toBeInTheDocument()
  })

  it("distinguishes INSUFFICIENT EVIDENCE (ranges only, no lockfile)", () => {
    render(
      <DependencyAnalysisCard
        summary={summary([
          eco({ outcome: "insufficient_evidence", packageCount: 0, sourceFile: "package.json", componentLanguage: "JavaScript", ecosystem: "npm", detail: "package.json declares dependencies but only with version ranges." }),
        ])}
      />,
    )
    expect(screen.getByText("Insufficient evidence")).toBeInTheDocument()
    expect(screen.getByText(/needs a lockfile/i)).toBeInTheDocument()
  })

  it("renders each component's ecosystem separately in a multi-component project", () => {
    render(
      <DependencyAnalysisCard
        summary={summary([
          eco({ ecosystem: "npm", componentLanguage: "JavaScript", componentRole: "frontend" }),
          eco({ ecosystem: "Maven", componentLanguage: "Java", componentRole: "backend", lockfileUsed: true }),
        ])}
      />,
    )
    expect(screen.getByText(/npm · JavaScript \(frontend\)/)).toBeInTheDocument()
    expect(screen.getByText(/Maven · Java \(backend\)/)).toBeInTheDocument()
  })

  it("does not pretend analysis happened when nothing ran", () => {
    render(<DependencyAnalysisCard summary={null} />)
    expect(screen.getByText(/did not run for this project/i)).toBeInTheDocument()
  })
})
