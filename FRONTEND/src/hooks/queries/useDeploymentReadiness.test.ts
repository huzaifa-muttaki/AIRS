import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { act, renderHook } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { createElement, type ReactNode } from "react"

import { useDeploymentReadinessByJob } from "./useDeploymentReadiness"
import { DeploymentValidationService } from "@/services/deploymentValidation.service"
import type { ValidationMatrix } from "@/types/deploymentValidation"

const getByJobId = vi.spyOn(DeploymentValidationService, "getByJobId")

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  return createElement(QueryClientProvider, { client }, children)
}

function fakeMatrix(verdict: ValidationMatrix["verdict"]): ValidationMatrix {
  return {
    jobId: "job-1",
    projectId: "p1",
    verdict,
    verdictReason: "r",
    engineVersion: "v2",
    checks: [],
    createdAt: new Date().toISOString(),
    readiness: null,
  }
}

beforeEach(() => {
  vi.useFakeTimers()
  getByJobId.mockReset()
})
afterEach(() => {
  vi.useRealTimers()
})

describe("useDeploymentReadinessByJob", () => {
  it("returns the verdict immediately when the matrix already exists (fast path)", async () => {
    getByJobId.mockResolvedValue(fakeMatrix("ready"))
    const { result } = renderHook(() => useDeploymentReadinessByJob("job-1"), { wrapper })

    await vi.waitFor(() => expect(result.current.matrix?.verdict).toBe("ready"))
    expect(result.current.isValidating).toBe(false)
    expect(result.current.isSlow).toBe(false)
    expect(result.current.hasGivenUp).toBe(false)
  })

  it("keeps polling well past the old 120s limit while the backend is still working", async () => {
    getByJobId.mockResolvedValue(null)
    const { result } = renderHook(() => useDeploymentReadinessByJob("job-1"), { wrapper })

    await vi.waitFor(() => expect(getByJobId).toHaveBeenCalledTimes(1))

    // Advance 5 minutes — the old hook stopped at 2 minutes (40 × 3s).
    await act(() => vi.advanceTimersByTimeAsync(5 * 60 * 1000))

    // Fast phase (0–2 min) at 3s + slow phase (2–5 min) at 15s ≈ 40 + 12 polls.
    expect(getByJobId.mock.calls.length).toBeGreaterThan(45)
    expect(result.current.matrix).toBeNull()
    expect(result.current.isValidating).toBe(true)
    expect(result.current.isSlow).toBe(true)
    expect(result.current.hasGivenUp).toBe(false)
  })

  it("stops polling and surfaces the verdict the moment the backend matrix appears", async () => {
    getByJobId.mockResolvedValue(null)
    const { result } = renderHook(() => useDeploymentReadinessByJob("job-1"), { wrapper })
    await vi.waitFor(() => expect(getByJobId).toHaveBeenCalled())

    await act(() => vi.advanceTimersByTimeAsync(30 * 1000))
    getByJobId.mockResolvedValue(fakeMatrix("not_ready"))
    await act(() => vi.advanceTimersByTimeAsync(3 * 1000))

    await vi.waitFor(() => expect(result.current.matrix?.verdict).toBe("not_ready"))
    const callsWhenResolved = getByJobId.mock.calls.length
    await act(() => vi.advanceTimersByTimeAsync(60 * 1000))
    expect(getByJobId.mock.calls.length).toBe(callsWhenResolved) // no further polling
  })

  it("gives up only after the genuine ~15 minute ceiling, and never fabricates a verdict", async () => {
    getByJobId.mockResolvedValue(null)
    const { result } = renderHook(() => useDeploymentReadinessByJob("job-1"), { wrapper })
    await vi.waitFor(() => expect(getByJobId).toHaveBeenCalled())

    await act(() => vi.advanceTimersByTimeAsync(10 * 60 * 1000))
    expect(result.current.hasGivenUp).toBe(false)

    await act(() => vi.advanceTimersByTimeAsync(6 * 60 * 1000))
    expect(result.current.hasGivenUp).toBe(true)
    expect(result.current.isValidating).toBe(false)
    expect(result.current.matrix).toBeNull() // never fabricated

    const callsAtCeiling = getByJobId.mock.calls.length
    await act(() => vi.advanceTimersByTimeAsync(5 * 60 * 1000))
    expect(getByJobId.mock.calls.length).toBe(callsAtCeiling) // polling has stopped
  })
})
