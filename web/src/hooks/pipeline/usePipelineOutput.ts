import { useQuery } from '@tanstack/react-query'
import { pipelineApi } from '@/services/pipelineApi'
import { pipelineKeys } from './usePipelineAssets'

export function usePipelineOutput(opts: {
  outputId?: number | null
  novelId?: number | null
  chapterNumber?: number | null
  assetKey?: string | null
  full?: boolean
  enabled?: boolean
}) {
  const enabled =
    opts.enabled !== false &&
    (opts.outputId != null ||
      (opts.novelId != null && opts.chapterNumber != null && Boolean(opts.assetKey)))

  return useQuery({
    queryKey: [
      ...pipelineKeys.all,
      'output',
      opts.outputId ?? null,
      opts.novelId ?? null,
      opts.chapterNumber ?? null,
      opts.assetKey ?? null,
      opts.full ?? false,
    ],
    enabled,
    queryFn: async () => {
      if (opts.outputId != null) {
        return pipelineApi.getOutputById(opts.outputId, { full: opts.full })
      }
      return pipelineApi.getOutputByScope({
        novel_id: opts.novelId!,
        chapter_number: opts.chapterNumber!,
        asset_key: opts.assetKey!,
        full: opts.full,
      })
    },
    retry: false,
  })
}
