import { useQuery } from "@tanstack/react-query"

import { queryKeys } from "@/config/queryKeys"
import { ProjectService } from "@/services/project.service"

/** Polls briefly since detection is a fast, async worker task started
 * right at upload — a first render commonly lands before it's done.
 * Stops once a real profile comes back (or the caller unmounts). */
export function useProjectProfile(projectId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.projects.profile(projectId ?? ""),
    queryFn: () => ProjectService.getProfile(projectId as string),
    enabled: Boolean(projectId),
    refetchInterval: (query) => (query.state.data ? false : 3000),
  })
}
