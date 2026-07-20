import type { PipelineEvent } from '@/types/pipeline'
import { ESSENTIAL_EVENT_TYPES, ESSENTIAL_LOG_LEVELS } from './constants'

export function isEssentialEvent(event: PipelineEvent): boolean {
  const type = event.type || ''
  if (ESSENTIAL_EVENT_TYPES.has(type)) return true
  if (type === 'LOG' || type.toUpperCase() === 'LOG') {
    return event.level != null && ESSENTIAL_LOG_LEVELS.has(String(event.level))
  }
  if (type.toUpperCase().includes('FAILURE') || type.toUpperCase().includes('ERROR')) {
    return true
  }
  return false
}

/** Local filter aligned with backend essential set (debug off). */
export function filterEvents(events: PipelineEvent[], debug: boolean): PipelineEvent[] {
  if (debug) return events
  return events.filter(isEssentialEvent)
}
