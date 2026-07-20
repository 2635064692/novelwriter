import { request, BASE_URL } from './apiClient'
import type {
  AssetNode,
  PipelineRun,
  PipelineJob,
  TriggerRunResponse,
  PipelineEvent,
  PipelineCheckpointResponse,
  PipelineOutputPayload,
} from '@/types/pipeline'

export const pipelineApi = {
  getAssets: () => request<{ nodes: AssetNode[] }>('/api/pipeline/assets'),

  getJobs: () => request<{ jobs: PipelineJob[] }>('/api/pipeline/jobs'),

  getRuns: (params?: { limit?: number; cursor?: string; novel_id?: number }) => {
    const qs = new URLSearchParams()
    if (params?.limit) qs.set('limit', String(params.limit))
    if (params?.cursor) qs.set('cursor', params.cursor)
    if (params?.novel_id !== undefined) qs.set('novel_id', String(params.novel_id))
    const query = qs.toString()
    return request<{ runs: PipelineRun[]; next_cursor: string | null }>(
      `/api/pipeline/runs${query ? `?${query}` : ''}`,
    )
  },

  getCheckpoints: (params: { novel_id: number; chapter_number?: number }) => {
    const qs = new URLSearchParams()
    qs.set('novel_id', String(params.novel_id))
    if (params.chapter_number !== undefined) qs.set('chapter_number', String(params.chapter_number))
    return request<PipelineCheckpointResponse>(`/api/pipeline/checkpoints?${qs.toString()}`)
  },

  triggerRun: (body: {
    asset_kind: string
    novel_id: number
    chapter_number?: number
  }) =>
    request<TriggerRunResponse>('/api/pipeline/runs', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  getOutputById: (outputId: number, opts?: { full?: boolean }) => {
    const qs = new URLSearchParams()
    if (opts?.full) qs.set('full', '1')
    const q = qs.toString()
    return request<PipelineOutputPayload>(
      `/api/pipeline/outputs/${outputId}${q ? `?${q}` : ''}`,
    )
  },

  getOutputByScope: (params: {
    novel_id: number
    chapter_number: number
    asset_key: string
    full?: boolean
  }) => {
    const qs = new URLSearchParams()
    qs.set('novel_id', String(params.novel_id))
    qs.set('chapter_number', String(params.chapter_number))
    qs.set('asset_key', params.asset_key)
    if (params.full) qs.set('full', '1')
    return request<PipelineOutputPayload>(`/api/pipeline/outputs?${qs.toString()}`)
  },
}

export async function* streamRunEvents(
  runId: string,
  opts?: { signal?: AbortSignal; verbose?: boolean },
): AsyncGenerator<PipelineEvent> {
  const qs = new URLSearchParams()
  if (opts?.verbose) qs.set('verbose', 'true')
  const query = qs.toString()
  const resp = await fetch(
    `${BASE_URL}/api/pipeline/runs/${runId}/events${query ? `?${query}` : ''}`,
    {
      credentials: 'include',
      signal: opts?.signal,
    },
  )
  if (!resp.ok) {
    let detail = ''
    try {
      detail = await resp.text()
    } catch {
      /* ignore */
    }
    throw new Error(detail || `HTTP ${resp.status}`)
  }
  if (!resp.body) throw new Error('Streaming response body is empty')

  const reader = resp.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const lines = buffer.split('\n')
    buffer = lines.pop()!
    for (const line of lines) {
      if (line.trim()) yield JSON.parse(line) as PipelineEvent
    }
  }
  const tail = buffer.trim()
  if (tail) yield JSON.parse(tail) as PipelineEvent
}
