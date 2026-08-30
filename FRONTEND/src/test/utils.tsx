import type { ReactElement, ReactNode } from "react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { MemoryRouter } from "react-router-dom"
import { render, type RenderOptions } from "@testing-library/react"

import { TooltipProvider } from "@/components/ui/tooltip"

export function makeQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0, staleTime: 0 },
      mutations: { retry: false },
    },
  })
}

interface Options extends Omit<RenderOptions, "wrapper"> {
  route?: string
  queryClient?: QueryClient
}

/** Renders with a real QueryClient + MemoryRouter but WITHOUT AuthProvider
 * — auth is mocked per-test where it matters, so tests don't hit the
 * bootstrap refresh call. */
export function renderWithProviders(ui: ReactElement, { route = "/", queryClient, ...options }: Options = {}) {
  const client = queryClient ?? makeQueryClient()
  function Wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={[route]}>
          <TooltipProvider delayDuration={0}>{children}</TooltipProvider>
        </MemoryRouter>
      </QueryClientProvider>
    )
  }
  return { queryClient: client, ...render(ui, { wrapper: Wrapper, ...options }) }
}
