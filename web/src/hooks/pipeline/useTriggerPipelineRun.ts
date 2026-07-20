import { useMutation, useQueryClient } from '@tanstack/react-query'
import { pipelineApi } from '@/services/pipelineApi'
import type { TriggerRunResponse } from '@/types/pipeline'
import { pipelineKeys } from './usePipelineAssets'

export type TriggerPipelineRunInput = {
  asset_kind: string
  novel_id: number
  chapter_number?: number
}

export function useTriggerPipelineRun() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (body: TriggerPipelineRunInput) => pipelineApi.triggerRun(body),
    onSuccess: (data: TriggerRunResponse) => {
      void queryClient.invalidateQueries({ queryKey: pipelineKeys.runs() })
      void queryClient.invalidateQueries({
        queryKey: pipelineKeys.checkpoints({
          novel_id: data.novel_id,
          chapter_number: data.chapter_number ?? undefined,
        }),
      })
    },
  })
}
