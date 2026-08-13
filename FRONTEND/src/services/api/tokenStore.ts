/**
 * Session token storage. The backend is Bearer-only (no cookies — see
 * `app/api/auth.py`), so something client-side has to persist the
 * refresh token across a page reload or every reload would force a
 * fresh login. Access token is kept in memory only (never localStorage)
 * and re-derived via `/auth/refresh` on load — a smaller XSS surface
 * than persisting both tokens, at the cost of one extra request on
 * first load.
 */

const REFRESH_TOKEN_KEY = "airs.refreshToken"

export interface TokenResponse {
  accessToken: string
  refreshToken: string
  tokenType: string
}

let accessToken: string | null = null

export function getAccessToken(): string | null {
  return accessToken
}

export function getRefreshToken(): string | null {
  return localStorage.getItem(REFRESH_TOKEN_KEY)
}

export function setTokens(tokens: TokenResponse): void {
  accessToken = tokens.accessToken
  localStorage.setItem(REFRESH_TOKEN_KEY, tokens.refreshToken)
}

export function clearTokens(): void {
  accessToken = null
  localStorage.removeItem(REFRESH_TOKEN_KEY)
}
