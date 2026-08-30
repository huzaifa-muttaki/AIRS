import { useRef } from "react"
import { useQuery } from "@tanstack/react-query"

import { queryKeys } from "@/config/queryKeys"
import { ProjectService } from "@/services/project.service"

/** ~1 minute of polling — detection is a fast worker task, but the
 * broker/worker could be down. After this we stop rather than poll
 * forever, and expose `isTimedOut` so the caller can say so. */
const MAX_POLLS = 20

/** Polls briefly since detection is a fast, async worker task started
 * right at upload — a first render commonly lands before it's done. */
export function useProjectProfile(projectId: string | undefined) {
  const polls = useRef(0)

  const query = useQuery({
    queryKey: queryKeys.projects.profile(projectId ?? ""),
    queryFn: async () => {
      polls.current += 1
      return ProjectService.getProfile(projectId as string)
    },
    enabled: Boolean(projectId),
    refetchInterval: (q) => (q.state.data || polls.current >= MAX_POLLS ? false : 3000),
  })

  return { ...query, isTimedOut: !query.data && polls.current >= MAX_POLLS }
}
