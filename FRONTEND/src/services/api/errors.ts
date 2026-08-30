export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = "ApiError"
    this.status = status
  }

  /** status 0 = the request never reached the backend (server down,
   * DNS failure, connection refused, offline). Distinct from a real
   * HTTP error the backend actually returned. */
  get isNetworkError(): boolean {
    return this.status === 0
  }
}

export const NETWORK_ERROR_MESSAGE =
  "Can't reach the AIRS backend. Make sure it's running (BACKEND\\start-dev.ps1) and try again."

export class NotFoundError extends ApiError {
  constructor(resource: string, id: string) {
    super(404, `${resource} "${id}" was not found`)
    this.name = "NotFoundError"
  }
}

/**
 * FastAPI error bodies are usually `{"detail": "message"}`, but
 * validation errors (422) come back as `{"detail": [{"msg": "...", ...}, ...]}`.
 * Falls back to the raw response text/status text if the body is
 * neither shape (e.g. an upstream proxy error page, or no backend at all).
 */
export function parseErrorMessage(status: number, rawBody: string, statusText: string): string {
  if (!rawBody) return statusText || `Request failed with status ${status}`
  try {
    const parsed = JSON.parse(rawBody) as { detail?: unknown }
    if (typeof parsed.detail === "string") return parsed.detail
    if (Array.isArray(parsed.detail)) {
      return parsed.detail
        .map((entry) =>
          entry && typeof entry === "object" && "msg" in entry
            ? String((entry as { msg: unknown }).msg)
            : String(entry)
        )
        .join("; ")
    }
  } catch {
    // Not JSON — fall through to the raw body.
  }
  return rawBody
}
