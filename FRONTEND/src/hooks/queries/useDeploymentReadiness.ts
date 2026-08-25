import { useQuery } from "@tanstack/react-query"

import { queryKeys } from "@/config/queryKeys"
import { DeploymentValidationService } from "@/services/deploymentValidation.service"

/** Polls briefly since the engine is dispatched async right after
 * report generation — a first render commonly lands before it's done.
 * Stops once a real matrix comes back. */
export function useDeploymentReadinessByProject(projectId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.deploymentReadiness.byProject(projectId ?? ""),
    queryFn: () => DeploymentValidationService.getLatestForProject(projectId as string),
    enabled: Boolean(projectId),
    refetchInterval: (query) => (query.state.data ? false : 3000),
  })
}
