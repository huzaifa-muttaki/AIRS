import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { apiClient } from "./client"
import { ApiError, NETWORK_ERROR_MESSAGE } from "./errors"
import { clearTokens } from "./tokenStore"

describe("apiClient network + error handling", () => {
  beforeEach(() => clearTokens())
  afterEach(() => vi.unstubAllGlobals())

  it("translates a fetch TypeError into ApiError(0) with a friendly message", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(new TypeError("Failed to fetch")),
    )
    await expect(apiClient.get("/dashboard/summary")).rejects.toMatchObject({
      status: 0,
      message: NETWORK_ERROR_MESSAGE,
    })
  })

  it("surfaces a FastAPI error detail on a non-ok response", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ detail: "Report not found" }), { status: 404 }),
      ),
    )
    const err = await apiClient.get("/reports/x").catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect((err as ApiError).status).toBe(404)
    expect((err as ApiError).message).toBe("Report not found")
  })

  it("returns undefined for a 204", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(null, { status: 204 })))
    await expect(apiClient.post("/auth/logout")).resolves.toBeUndefined()
  })
})
