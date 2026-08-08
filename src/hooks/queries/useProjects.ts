import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { queryKeys } from "@/config/queryKeys"
import { ProjectService } from "@/services/project.service"
import type { UploadProjectInput } from "@/types/project"

export function useProjects() {
  return useQuery({
    queryKey: queryKeys.projects.list(),
    queryFn: () => ProjectService.list(),
  })
}

export function useProject(id: string | undefined) {
  return useQuery({
    queryKey: queryKeys.projects.detail(id ?? ""),
    queryFn: () => ProjectService.getById(id as string),
    enabled: Boolean(id),
  })
}

export function useUploadProject() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (input: UploadProjectInput) => ProjectService.upload(input),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.projects.list() })
    },
  })
}
