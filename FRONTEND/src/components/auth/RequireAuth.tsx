import type { ReactNode } from "react"
import { Navigate, useLocation } from "react-router-dom"

import { LoadingState } from "@/components/common/LoadingState"
import { useAuth } from "@/context/AuthContext"

/** Redirects to `/login` when there's no valid session — every route
 * below was reachable unauthenticated before real auth existed. */
export function RequireAuth({ children }: { children: ReactNode }) {
  const { isAuthenticated, isLoading } = useAuth()
  const location = useLocation()

  if (isLoading) {
    return <LoadingState label="Loading…" />
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location }} replace />
  }

  return <>{children}</>
}
