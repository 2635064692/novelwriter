import { useQuery } from '@tanstack/react-query'
import { pipelineApi } from '@/services/pipelineApi'

export const pipelineKeys = {
  all: ['pipeline'] as const,
  assets: () => [...pipelineKeys.all, 'assets'] as const,
  jobs: () => [...pipelineKeys.all, 'jobs'] as const,
  runs: () => [...pipelineKeys.all, 'runs'] as const,
  runsFiltered: (filters: Record<string, unknown>) =>
    [...pipelineKeys.runs(), filters] as const,
  checkpoints: (filters: Record<string, unknown>) =>
    [...pipelineKeys.all, 'checkpoints', filters] as const,
}

export function usePipelineAssets() {
  return useQuery({
    queryKey: pipelineKeys.assets(),
    queryFn: () => pipelineApi.getAssets(),
    staleTime: 60_000,
  })
}
