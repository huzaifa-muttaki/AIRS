import { describe, expect, it } from "vitest"
import { render, screen } from "@testing-library/react"

import { RecommendationCard } from "./RecommendationCard"
import type { Recommendation } from "@/types"

const base: Recommendation = {
  id: "1",
  title: "Unused import subprocess",
  description: "The `subprocess` module is imported but never used.",
  severity: "medium",
  category: "maintainability",
  effort: "Small",
}

describe("RecommendationCard", () => {
  it("shows the title, description and severity", () => {
    render(<RecommendationCard recommendation={base} />)
    expect(screen.getByText("Unused import subprocess")).toBeInTheDocument()
    expect(screen.getByText(/never used/)).toBeInTheDocument()
    expect(screen.getByText("medium")).toBeInTheDocument()
  })

  it("shows the file:line + tool evidence when present", () => {
    render(
      <RecommendationCard
        recommendation={{ ...base, filePath: "app/main.py", lineNumber: 12, source: "pylint", ruleId: "W0611" }}
      />,
    )
    expect(screen.getByText("app/main.py:12")).toBeInTheDocument()
    expect(screen.getByText("via pylint")).toBeInTheDocument()
    expect(screen.getByText("W0611")).toBeInTheDocument()
  })

  it("omits the evidence row entirely when there is no location", () => {
    render(<RecommendationCard recommendation={base} />)
    expect(screen.queryByText(/via /)).toBeNull()
  })
})
