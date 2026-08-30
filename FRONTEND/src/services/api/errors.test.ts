import { describe, expect, it } from "vitest"

import { ApiError, NETWORK_ERROR_MESSAGE, parseErrorMessage } from "./errors"

describe("parseErrorMessage", () => {
  it("returns a plain-string FastAPI detail verbatim", () => {
    expect(parseErrorMessage(404, JSON.stringify({ detail: "Project not found" }), "Not Found")).toBe(
      "Project not found",
    )
  })

  it("joins a FastAPI 422 validation-error list", () => {
    const body = JSON.stringify({ detail: [{ msg: "field required" }, { msg: "value is not a valid email" }] })
    expect(parseErrorMessage(422, body, "Unprocessable Entity")).toBe(
      "field required; value is not a valid email",
    )
  })

  it("falls back to the raw body when it isn't a FastAPI shape", () => {
    expect(parseErrorMessage(502, "<html>Bad Gateway</html>", "Bad Gateway")).toBe("<html>Bad Gateway</html>")
  })

  it("falls back to status text when the body is empty", () => {
    expect(parseErrorMessage(500, "", "Internal Server Error")).toBe("Internal Server Error")
  })
})

describe("ApiError", () => {
  it("flags status 0 as a network error", () => {
    expect(new ApiError(0, NETWORK_ERROR_MESSAGE).isNetworkError).toBe(true)
    expect(new ApiError(401, "nope").isNetworkError).toBe(false)
  })
})
