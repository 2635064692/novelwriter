import { useState, useEffect, useRef, useCallback } from 'react'
import { streamRunEvents } from '@/services/pipelineApi'
import type { PipelineEvent } from '@/types/pipeline'
import { filterEvents } from '@/lib/pipeline/filterEvents'

export type RunEventsStatus =
  | 'idle'
  | 'loading'
  | 'streaming'
  | 'complete'
  | 'error'

export function useRunEvents(runId: string | null, verbose = false) {
  const [events, setEvents] = useState<PipelineEvent[]>([])
  const [status, setStatus] = useState<RunEventsStatus>('idle')
  const [error, setError] = useState<string | null>(null)
  const abortRef = useRef<AbortController | null>(null)

  const start = useCallback(async (id: string, verboseFlag: boolean) => {
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller

    setEvents([])
    setStatus('loading')
    setError(null)

    try {
      const gen = streamRunEvents(id, { signal: controller.signal, verbose: verboseFlag })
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
      start(runId, verbose)
    } else {
      setEvents([])
      setStatus('idle')
      setError(null)
    }
    return () => {
      abortRef.current?.abort()
    }
  }, [runId, verbose, start])

  /** Client-side safety filter when stream already arrived (e.g. backend ignores verbose). */
  const visibleEvents = filterEvents(events, verbose)

  return { events: visibleEvents, rawEvents: events, status, error }
}
