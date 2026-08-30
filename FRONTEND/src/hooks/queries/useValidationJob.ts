import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { queryKeys } from "@/config/queryKeys"
import { AnalysisService } from "@/services/analysis.service"
import { isJobTerminal } from "@/types/validation"
import type { Project } from "@/types/project"

const POLL_INTERVAL_MS = 2000

/**
 * Polls the job until it reaches a terminal stage, then stops on its own
 * — no manual clearInterval bookkeeping in the component. Swapping the
 * backend for real websocket/SSE push later just means dropping
 * `refetchInterval`.
 */
export function useValidationJob(jobId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.validationJobs.detail(jobId ?? ""),
    queryFn: () => AnalysisService.getJob(jobId as string),
    enabled: Boolean(jobId),
    refetchInterval: (query) => (query.state.data && isJobTerminal(query.state.data) ? false : POLL_INTERVAL_MS),
  })
}

export function useStartValidation() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (project: Project) => AnalysisService.start(project),
    onSuccess: (job) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.projects.detail(job.projectId) })
      queryClient.invalidateQueries({ queryKey: queryKeys.projects.list() })
    },
  })
}

/** Re-run analysis for a project straight from its report page, without
 * needing the full Project object (only the id is used server-side). */
export function useRerunValidation(projectId: string | undefined) {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: () => AnalysisService.start({ id: projectId } as Project),
    onSuccess: (job) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.projects.detail(job.projectId) })
      queryClient.invalidateQueries({ queryKey: queryKeys.projects.list() })
      queryClient.invalidateQueries({ queryKey: queryKeys.history.list() })
    },
  })
}

export function useCancelValidation(jobId: string | undefined) {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: () => AnalysisService.cancel(jobId as string),
    onSuccess: (job) => {
      queryClient.setQueryData(queryKeys.validationJobs.detail(job.id), job)
      queryClient.invalidateQueries({ queryKey: queryKeys.projects.detail(job.projectId) })
      queryClient.invalidateQueries({ queryKey: queryKeys.projects.list() })
    },
  })
}
