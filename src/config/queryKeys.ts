/**
 * Centralized query key factory. Every hook in `hooks/queries` builds its
 * key from here so cache invalidation (e.g. after starting a new
 * validation job) never relies on hand-typed string arrays drifting out
 * of sync across files.
 */
export const queryKeys = {
  projects: {
    all: ["projects"] as const,
    list: () => [...queryKeys.projects.all, "list"] as const,
    detail: (id: string) => [...queryKeys.projects.all, "detail", id] as const,
  },
  validationJobs: {
    all: ["validationJobs"] as const,
    detail: (id: string) => [...queryKeys.validationJobs.all, "detail", id] as const,
  },
  reports: {
    all: ["reports"] as const,
    detail: (id: string) => [...queryKeys.reports.all, "detail", id] as const,
    byProject: (projectId: string) => [...queryKeys.reports.all, "byProject", projectId] as const,
  },
  history: {
    all: ["validationHistory"] as const,
    list: () => [...queryKeys.history.all, "list"] as const,
  },
  dashboard: {
    summary: () => ["dashboardSummary"] as const,
  },
  user: {
    current: () => ["currentUser"] as const,
  },
} as const
