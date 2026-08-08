import { createContext, useContext, type ReactNode } from "react"
import { useQuery } from "@tanstack/react-query"

import { queryKeys } from "@/config/queryKeys"
import { UserService } from "@/services/user.service"
import type { User } from "@/types/user"

interface AuthContextValue {
  user: User | undefined
  isAuthenticated: boolean
  isLoading: boolean
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined)

/**
 * Placeholder session provider. There is no real login yet — `LoginPage`
 * simulates one — but every consumer already reads the user through this
 * seam, so wiring real authentication later is contained to this file.
 */
export function AuthProvider({ children }: { children: ReactNode }) {
  const { data: user, isLoading } = useQuery({
    queryKey: queryKeys.user.current(),
    queryFn: () => UserService.getCurrent(),
    staleTime: Infinity,
  })

  return (
    <AuthContext.Provider value={{ user, isAuthenticated: Boolean(user), isLoading }}>
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext)
  if (!context) throw new Error("useAuth must be used within an AuthProvider")
  return context
}
