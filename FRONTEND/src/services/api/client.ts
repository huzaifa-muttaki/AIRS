import { env } from "@/config/env"
import { ApiError, NETWORK_ERROR_MESSAGE, parseErrorMessage } from "@/services/api/errors"
import { clearTokens, getAccessToken, getRefreshToken, setTokens, type TokenResponse } from "@/services/api/tokenStore"

/** `fetch` rejects with a TypeError when the request never reaches the
 * server (offline, connection refused, DNS). Translate that into an
 * ApiError(0, …) so callers get a clear, consistent message instead of
 * a raw "TypeError: Failed to fetch". */
async function safeFetch(input: string, init: RequestInit): Promise<Response> {
  try {
    return await fetch(input, init)
  } catch (err) {
    if (err instanceof ApiError) throw err
    throw new ApiError(0, NETWORK_ERROR_MESSAGE)
  }
}

/**
 * Real HTTP client for the AIRS FastAPI backend. Injects the current
 * access token (if any), transparently refreshes and retries once on a
 * 401 (see `refreshAccessToken`), and understands both plain-string and
 * validation-error-list FastAPI error bodies (`services/api/errors.ts`).
 */

let refreshPromise: Promise<boolean> | null = null

/** Deliberately raw `fetch`, not a recursive `request()` call — a 401
 * from `/auth/refresh` itself must never trigger another refresh attempt. */
async function refreshAccessToken(): Promise<boolean> {
  const refreshToken = getRefreshToken()
  if (!refreshToken) return false

  // De-duplicates concurrent 401s that land while a refresh is already in flight.
  if (!refreshPromise) {
    refreshPromise = (async () => {
      try {
        const response = await fetch(`${env.apiBaseUrl}/auth/refresh`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ refreshToken }),
        })
        if (response.status === 401 || response.status === 403) {
          // The refresh token itself is genuinely invalid — end the session.
          clearTokens()
          return false
        }
        if (!response.ok) {
          // A transient server error (500/503) — keep the tokens, the
          // caller's original request will surface the failure.
          return false
        }
        setTokens((await response.json()) as TokenResponse)
        return true
      } catch {
        // Network error — the backend is unreachable. Do NOT clear the
        // tokens; the session may still be valid once it comes back.
        return false
      } finally {
        refreshPromise = null
      }
    })()
  }
  return refreshPromise
}

function serializeBody(body?: unknown): BodyInit | undefined {
  if (body === undefined) return undefined
  if (body instanceof FormData) return body
  return JSON.stringify(body)
}

async function request<T>(path: string, init: RequestInit = {}, isRetry = false): Promise<T> {
  const isFormData = init.body instanceof FormData
  const token = getAccessToken()

  const headers: Record<string, string> = { ...(init.headers as Record<string, string> | undefined) }
  // FormData sets its own multipart Content-Type (with boundary) — never override it.
  if (!isFormData) headers["Content-Type"] = "application/json"
  if (token) headers.Authorization = `Bearer ${token}`

  const response = await safeFetch(`${env.apiBaseUrl}${path}`, { ...init, headers })

  if (response.status === 401 && !isRetry && getRefreshToken()) {
    const refreshed = await refreshAccessToken()
    if (refreshed) return request<T>(path, init, true)
  }

  if (!response.ok) {
    const body = await response.text().catch(() => "")
    throw new ApiError(response.status, parseErrorMessage(response.status, body, response.statusText))
  }

  if (response.status === 204) {
    return undefined as T
  }

  return (await response.json()) as T
}

export const apiClient = {
  get: <T>(path: string) => request<T>(path, { method: "GET" }),
  post: <T>(path: string, body?: unknown) => request<T>(path, { method: "POST", body: serializeBody(body) }),
  patch: <T>(path: string, body?: unknown) => request<T>(path, { method: "PATCH", body: serializeBody(body) }),
  delete: <T>(path: string) => request<T>(path, { method: "DELETE" }),
}
