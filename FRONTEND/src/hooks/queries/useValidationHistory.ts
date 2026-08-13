import { useQuery } from "@tanstack/react-query"

import { queryKeys } from "@/config/queryKeys"
import { ReportService } from "@/services/report.service"

export function useValidationHistory() {
  return useQuery({
    queryKey: queryKeys.history.list(),
    queryFn: () => ReportService.listHistory(),
  })
}
