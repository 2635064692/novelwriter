/** Graphiti chapter ingest asset chain (mirrors backend GRAPHITI_INGEST_ASSET_KEYS). */
export const GRAPHITI_INGEST_ASSET_KEYS = [
  'graphiti_source_chapters',
  'chapter_summary_payload',
  'graphiti_episode_requests',
  'chapter_graph_payload',
  'graphiti_ingest_result',
  'graphiti_ingest_status',
] as const

export type GraphitiIngestAssetKey = (typeof GRAPHITI_INGEST_ASSET_KEYS)[number]

export const ESSENTIAL_EVENT_TYPES = new Set([
  'STEP_START',
  'STEP_SUCCESS',
  'STEP_FAILURE',
  'ASSET_MATERIALIZATION',
  'RUN_START',
  'RUN_SUCCESS',
  'RUN_FAILURE',
  'error',
  'ERROR',
])

export const ESSENTIAL_LOG_LEVELS = new Set(['ERROR', 'CRITICAL', 'error', 'critical'])
