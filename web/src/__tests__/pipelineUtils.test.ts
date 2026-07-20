import { describe, it, expect } from 'vitest'
import { filterEvents, isEssentialEvent } from '@/lib/pipeline/filterEvents'
import { evaluateClientRerun } from '@/lib/pipeline/rerunPolicy'
import type { PipelineEvent, PipelineRun, PipelineCheckpointResponse } from '@/types/pipeline'

const baseRun = (over: Partial<PipelineRun> = {}): PipelineRun => ({
  run_id: 'run-1',
  job_name: 'graphiti_ingest_job',
  status: 'SUCCESS',
  tags: {},
  start_time: 1,
  end_time: 2,
  create_timestamp: null,
  novel_id: 42,
  asset_kind: 'graphiti',
  workflow_key: null,
  chapter_number: 3,
  job_status: 'completed',
  ...over,
})

describe('filterEvents', () => {
  const events: PipelineEvent[] = [
    { type: 'STEP_START', step_key: 'a', asset_key: null, message: '', level: null, metadata: {}, timestamp: 1 },
    { type: 'ENGINE_EVENT', step_key: null, asset_key: null, message: 'noise', level: null, metadata: {}, timestamp: 2 },
    { type: 'LOG', step_key: null, asset_key: null, message: 'err', level: 'ERROR', metadata: {}, timestamp: 3 },
    { type: 'LOG', step_key: null, asset_key: null, message: 'info', level: 'INFO', metadata: {}, timestamp: 4 },
  ]

  it('keeps essential types when debug is off', () => {
    const filtered = filterEvents(events, false)
    expect(filtered.map((e) => e.type)).toEqual(['STEP_START', 'LOG'])
    expect(isEssentialEvent(events[1])).toBe(false)
  })

  it('returns all events when debug is on', () => {
    expect(filterEvents(events, true)).toHaveLength(4)
  })
})

describe('evaluateClientRerun', () => {
  it('allows rerun when run failed', () => {
    const r = evaluateClientRerun(baseRun({ status: 'FAILURE', job_status: 'failed' }), null)
    expect(r.allowed).toBe(true)
  })

  it('blocks successful completed graphiti run', () => {
    const cps: PipelineCheckpointResponse = {
      novel_id: 42,
      chapter_number: 3,
      asset_order: ['a', 'b'],
      summary: { total: 2, by_status: { completed: 2 } },
      checkpoints: [
        {
          novel_id: 42,
          asset_kind: 'graphiti',
          chapter_number: 3,
          dagster_asset_key: 'a',
          status: 'completed',
          input_fingerprint: '',
          dagster_run_id: 'run-1',
          attempt_count: 1,
          error: null,
          details: {},
          output: null,
          started_at: null,
          finished_at: null,
          updated_at: null,
        },
        {
          novel_id: 42,
          asset_kind: 'graphiti',
          chapter_number: 3,
          dagster_asset_key: 'b',
          status: 'completed',
          input_fingerprint: '',
          dagster_run_id: 'run-1',
          attempt_count: 1,
          error: null,
          details: {},
          output: null,
          started_at: null,
          finished_at: null,
          updated_at: null,
        },
      ],
    }
    const r = evaluateClientRerun(baseRun({ status: 'SUCCESS' }), cps)
    expect(r.allowed).toBe(false)
    expect(r.reasonCode).toBe('RERUN_NOT_ALLOWED')
  })

  it('blocks in-flight runs', () => {
    const r = evaluateClientRerun(baseRun({ status: 'STARTED', job_status: 'running' }), null)
    expect(r.allowed).toBe(false)
    expect(r.reasonCode).toBe('RERUN_IN_FLIGHT')
  })

  it('allows stale checkpoint', () => {
    const cps: PipelineCheckpointResponse = {
      novel_id: 42,
      chapter_number: 3,
      asset_order: ['a'],
      summary: { total: 1, by_status: { stale: 1 } },
      checkpoints: [
        {
          novel_id: 42,
          asset_kind: 'graphiti',
          chapter_number: 3,
          dagster_asset_key: 'a',
          status: 'stale',
          input_fingerprint: '',
          dagster_run_id: 'run-1',
          attempt_count: 1,
          error: null,
          details: {},
          output: null,
          started_at: null,
          finished_at: null,
          updated_at: null,
        },
      ],
    }
    const r = evaluateClientRerun(baseRun({ status: 'SUCCESS' }), cps)
    expect(r.allowed).toBe(true)
  })
})
