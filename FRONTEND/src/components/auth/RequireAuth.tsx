import type { ReactNode } from "react"
import { Navigate, useLocation } from "react-router-dom"

import { LoadingState } from "@/components/common/LoadingState"
import { ErrorState } from "@/components/common/ErrorState"
import { useAuth } from "@/context/AuthContext"

/** Redirects to `/login` when there's no valid session — every route
 * below was reachable unauthenticated before real auth existed. A
 * backend that's merely unreachable is treated as "try again", not
 * "you're logged out": the stored session is kept intact. */
export function RequireAuth({ children }: { children: ReactNode }) {
  const { isAuthenticated, isLoading, isBackendUnreachable, retryBootstrap } = useAuth()
  const location = useLocation()

  if (isLoading) {
    return <LoadingState label="Loading…" />
  }

  if (isBackendUnreachable) {
    return (
      <div className="flex min-h-svh items-center justify-center p-6">
        <ErrorState
          title="Can't reach the AIRS backend"
          message="Your session is still saved. Start the backend (BACKEND\start-dev.ps1), then retry."
          onRetry={retryBootstrap}
        />
      </div>
    )
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location }} replace />
  }

  return <>{children}</>
}
