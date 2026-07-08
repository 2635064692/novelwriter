import { useQuery } from '@tanstack/react-query'
import { pipelineApi } from '@/services/pipelineApi'
import { pipelineKeys } from './usePipelineAssets'

export function usePipelineRuns(params?: { limit?: number; cursor?: string; novel_id?: number }) {
  return useQuery({
    queryKey: pipelineKeys.runsFiltered(params ?? {}),
    queryFn: () => pipelineApi.getRuns(params),
    staleTime: 10_000,
    refetchInterval: 15_000,
  })
}
