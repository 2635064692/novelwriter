import { useState, useEffect, useRef, useCallback } from 'react'
import { streamRunEvents } from '@/services/pipelineApi'
import type { PipelineEvent } from '@/types/pipeline'

export type RunEventsStatus =
  | 'idle'
  | 'loading'
  | 'streaming'
  | 'complete'
  | 'error'

export function useRunEvents(runId: string | null) {
  const [events, setEvents] = useState<PipelineEvent[]>([])
  const [status, setStatus] = useState<RunEventsStatus>('idle')
  const [error, setError] = useState<string | null>(null)
  const abortRef = useRef<AbortController | null>(null)

  const start = useCallback(async (id: string) => {
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller

    setEvents([])
    setStatus('loading')
    setError(null)

    try {
      const gen = streamRunEvents(id, { signal: controller.signal })
      setStatus('streaming')
      for await (const event of gen) {
        setEvents((prev) => [...prev, event])
      }
      setStatus('complete')
    } catch (err) {
      if ((err as Error).name === 'AbortError') return
      setError(err instanceof Error ? err.message : 'Unknown error')
      setStatus('error')
    }
  }, [])

  useEffect(() => {
    if (runId) {
      start(runId)
    } else {
      setEvents([])
      setStatus('idle')
      setError(null)
    }
    return () => {
      abortRef.current?.abort()
    }
  }, [runId, start])

  return { events, status, error }
}
