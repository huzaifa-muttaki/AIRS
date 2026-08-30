import { describe, expect, it } from "vitest"
import { screen } from "@testing-library/react"

import { DeploymentReadinessCard } from "./DeploymentReadinessCard"
import { renderWithProviders } from "@/test/utils"
import type { ValidationCheck, ValidationMatrix } from "@/types/deploymentValidation"

function check(over: Partial<ValidationCheck>): ValidationCheck {
  return {
    checkId: "structure.entry_point",
    category: "project_structure",
    status: "pass",
    applicable: true,
    blocking: true,
    advisory: false,
    summary: "ok",
    evidence: {},
    startedAt: "x",
    completedAt: "x",
    durationMs: 0,
    componentId: null,
    componentRole: null,
    componentLanguage: null,
    ...over,
  }
}

function matrix(checks: ValidationCheck[]): ValidationMatrix {
  return {
    jobId: "j",
    projectId: "p",
    verdict: "ready",
    verdictReason: "All applicable checks passed.",
    engineVersion: "v2",
    checks,
    createdAt: new Date().toISOString(),
    readiness: null,
  }
}

describe("DeploymentReadinessCard", () => {
  it("labels an advisory check as Advisory, not Blocking/Non-blocking", () => {
    renderWithProviders(
      <DeploymentReadinessCard
        matrix={matrix([
          check({
            checkId: "configuration.environment",
            category: "configuration",
            status: "not_assessed",
            blocking: false,
            advisory: true,
            summary: "Advisory: this project documents its environment configuration…",
          }),
        ])}
      />,
    )
    expect(screen.getByText("Advisory")).toBeInTheDocument()
    // an advisory check is never shown as a blocking gate
    expect(screen.queryByText("Blocking")).not.toBeInTheDocument()
  })

  it("still labels a real blocking check as Blocking", () => {
    renderWithProviders(
      <DeploymentReadinessCard
        matrix={matrix([check({ checkId: "build.build", category: "build", status: "fail", blocking: true })])}
      />,
    )
    expect(screen.getByText("Blocking")).toBeInTheDocument()
    expect(screen.queryByText("Advisory")).not.toBeInTheDocument()
  })
})
