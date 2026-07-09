import { useQuery } from '@tanstack/react-query'
import { pipelineApi } from '@/services/pipelineApi'
import { pipelineKeys } from './usePipelineAssets'

export function usePipelineJobs() {
  return useQuery({
    queryKey: pipelineKeys.jobs(),
    queryFn: () => pipelineApi.getJobs(),
    staleTime: 60_000,
  })
}
