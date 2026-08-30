import { describe, expect, it } from "vitest"
import { render, screen } from "@testing-library/react"

import { StatusBadge } from "./StatusBadge"

describe("StatusBadge", () => {
  it("renders the deployment-verdict labels with the right tone", () => {
    const { container } = render(<StatusBadge status="Ready" />)
    expect(screen.getByText("Ready")).toBeInTheDocument()
    expect(container.querySelector(".text-success")).toBeTruthy()
  })

  it("uses a destructive tone for Not Ready", () => {
    const { container } = render(<StatusBadge status="Not Ready" />)
    expect(container.querySelector(".text-destructive")).toBeTruthy()
  })

  it("uses a neutral tone for Insufficient Evidence — not red", () => {
    const { container } = render(<StatusBadge status="Insufficient Evidence" />)
    expect(container.querySelector(".text-destructive")).toBeFalsy()
    expect(screen.getByText("Insufficient Evidence")).toBeInTheDocument()
  })

  it("falls back gracefully for an unknown status string", () => {
    render(<StatusBadge status="Something New" />)
    expect(screen.getByText("Something New")).toBeInTheDocument()
  })
})
