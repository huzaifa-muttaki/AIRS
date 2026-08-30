import { createContext, useContext, useCallback, useEffect, useState, type ReactNode } from "react"
import { useQuery, useQueryClient } from "@tanstack/react-query"

import { queryKeys } from "@/config/queryKeys"
import { apiClient } from "@/services/api/client"
import { ApiError } from "@/services/api/errors"
import { clearTokens, getRefreshToken, setTokens, type TokenResponse } from "@/services/api/tokenStore"
import { UserService } from "@/services/user.service"
import type { User } from "@/types/user"

type AuthStatus = "loading" | "authenticated" | "unauthenticated" | "backend-unreachable"

interface AuthContextValue {
  user: User | undefined
  isAuthenticated: boolean
  isLoading: boolean
  /** The backend couldn't be reached during session bootstrap — the
   * stored session may still be valid. Distinct from unauthenticated. */
  isBackendUnreachable: boolean
  retryBootstrap: () => void
  login: (email: string, password: string) => Promise<void>
  register: (name: string, email: string, password: string) => Promise<void>
  loginWithGoogle: (idToken: string) => Promise<void>
  logout: () => Promise<void>
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined)

/**
 * Real session provider. The backend is Bearer-only with no cookies
 * (`app/api/auth.py`), so on mount this silently exchanges a persisted
 * refresh token (`services/api/tokenStore.ts`) for a fresh access token
 * before anything else renders as "authenticated" — otherwise every
 * page reload would force a re-login.
 */
export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const [status, setStatus] = useState<AuthStatus>("loading")
  const [bootstrapNonce, setBootstrapNonce] = useState(0)

  const retryBootstrap = useCallback(() => {
    setStatus("loading")
    setBootstrapNonce((n) => n + 1)
  }, [])

  useEffect(() => {
    let cancelled = false
    async function bootstrap() {
      const refreshToken = getRefreshToken()
      if (!refreshToken) {
        if (!cancelled) setStatus("unauthenticated")
        return
      }
      try {
        const tokens = await apiClient.post<TokenResponse>("/auth/refresh", { refreshToken })
        setTokens(tokens)
        if (!cancelled) setStatus("authenticated")
      } catch (err) {
        if (err instanceof ApiError && err.isNetworkError) {
          // The backend is down — keep the stored session, don't log the
          // user out over a transient outage. RequireAuth shows a retry
          // screen for this state.
          if (!cancelled) setStatus("backend-unreachable")
          return
        }
        clearTokens()
        if (!cancelled) setStatus("unauthenticated")
      }
    }
    void bootstrap()
    return () => {
      cancelled = true
    }
  }, [bootstrapNonce])

  const userQuery = useQuery({
    queryKey: queryKeys.user.current(),
    queryFn: () => UserService.getCurrent(),
    enabled: status === "authenticated",
    retry: false,
    staleTime: Infinity,
  })

  async function login(email: string, password: string) {
    const tokens = await apiClient.post<TokenResponse>("/auth/login", { email, password })
    setTokens(tokens)
    setStatus("authenticated")
    await queryClient.invalidateQueries({ queryKey: queryKeys.user.current() })
  }

  async function register(name: string, email: string, password: string) {
    await apiClient.post("/auth/register", { name, email, password })
    await login(email, password)
  }

  async function loginWithGoogle(idToken: string) {
    // Same TokenResponse shape as password login — POST /auth/google
    // issues/links through the identical JWT pipeline, so this needs no
    // separate session-handling logic.
    const tokens = await apiClient.post<TokenResponse>("/auth/google", { idToken })
    setTokens(tokens)
    setStatus("authenticated")
    await queryClient.invalidateQueries({ queryKey: queryKeys.user.current() })
  }

  async function logout() {
    try {
      await apiClient.post("/auth/logout")
    } catch {
      // Best-effort — the session ends locally regardless of whether the
      // server-side revoke call itself succeeded (e.g. an already-expired token).
    }
    clearTokens()
    setStatus("unauthenticated")
    queryClient.clear()
  }

  const isLoading = status === "loading" || (status === "authenticated" && userQuery.isLoading)

  return (
    <AuthContext.Provider
      value={{
        user: userQuery.data,
        isAuthenticated: status === "authenticated" && Boolean(userQuery.data),
        isLoading,
        isBackendUnreachable: status === "backend-unreachable",
        retryBootstrap,
        login,
        register,
        loginWithGoogle,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext)
  if (!context) throw new Error("useAuth must be used within an AuthProvider")
  return context
}
