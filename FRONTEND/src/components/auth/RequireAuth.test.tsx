import { describe, expect, it, vi } from "vitest"
import { screen } from "@testing-library/react"
import { Routes, Route } from "react-router-dom"

import { RequireAuth } from "./RequireAuth"
import { renderWithProviders } from "@/test/utils"

const mockAuth = vi.fn()
vi.mock("@/context/AuthContext", () => ({
  useAuth: () => mockAuth(),
}))

function setup(route = "/dashboard") {
  return renderWithProviders(
    <Routes>
      <Route path="/login" element={<div>Login screen</div>} />
      <Route
        path="/dashboard"
        element={
          <RequireAuth>
            <div>Protected content</div>
          </RequireAuth>
        }
      />
    </Routes>,
    { route },
  )
}

describe("RequireAuth", () => {
  it("renders children when authenticated", () => {
    mockAuth.mockReturnValue({ isAuthenticated: true, isLoading: false, isBackendUnreachable: false })
    setup()
    expect(screen.getByText("Protected content")).toBeInTheDocument()
  })

  it("redirects to /login when unauthenticated", () => {
    mockAuth.mockReturnValue({ isAuthenticated: false, isLoading: false, isBackendUnreachable: false })
    setup()
    expect(screen.getByText("Login screen")).toBeInTheDocument()
    expect(screen.queryByText("Protected content")).toBeNull()
  })

  it("shows a retry screen (NOT a login redirect) when the backend is unreachable", () => {
    const retry = vi.fn()
    mockAuth.mockReturnValue({
      isAuthenticated: false,
      isLoading: false,
      isBackendUnreachable: true,
      retryBootstrap: retry,
    })
    setup()
    expect(screen.getByText(/Can't reach the AIRS backend/i)).toBeInTheDocument()
    expect(screen.queryByText("Login screen")).toBeNull()
  })

  it("shows a loading state while auth is resolving", () => {
    mockAuth.mockReturnValue({ isAuthenticated: false, isLoading: true, isBackendUnreachable: false })
    setup()
    expect(screen.queryByText("Login screen")).toBeNull()
    expect(screen.queryByText("Protected content")).toBeNull()
  })
})
