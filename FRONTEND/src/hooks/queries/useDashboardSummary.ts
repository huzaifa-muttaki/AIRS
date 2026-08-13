import { useQuery } from "@tanstack/react-query"

import { queryKeys } from "@/config/queryKeys"
import { apiClient } from "@/services/api/client"
import type { DashboardSummary } from "@/types/report"

/** A single real call — the backend does this composition server-side
 * (`GET /dashboard/summary`, `app/api/dashboard.py`), exactly as this
 * hook's own mock-era comment anticipated. */
export function useDashboardSummary() {
  return useQuery({
    queryKey: queryKeys.dashboard.summary(),
    queryFn: () => apiClient.get<DashboardSummary>("/dashboard/summary"),
  })
}
