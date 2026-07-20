import { useQuery } from '@tanstack/react-query'
import { pipelineApi } from '@/services/pipelineApi'
import { pipelineKeys } from './usePipelineAssets'

export function usePipelineCheckpoints(params?: { novel_id?: number; chapter_number?: number | null }) {
  const enabled = typeof params?.novel_id === 'number'
  return useQuery({
    queryKey: pipelineKeys.checkpoints(params ?? {}),
    queryFn: () =>
      pipelineApi.getCheckpoints({
        novel_id: params!.novel_id!,
        chapter_number: params?.chapter_number ?? undefined,
      }),
    enabled,
    staleTime: 10_000,
    refetchInterval: 15_000,
  })
}
