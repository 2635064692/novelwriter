import { describe, expect, it } from 'vitest'
import { ApiError } from '@/services/apiClient'
import {
  GRAPHITI_LATEST_INGEST_HALTED,
  isGraphitiLatestIngestHaltedError,
  isLatestIngestHaltBlockingContinue,
} from '@/lib/graphitiHalt'

describe('isLatestIngestHaltBlockingContinue', () => {
  it('blocks when latest chapter ingest is halted', () => {
    expect(isLatestIngestHaltBlockingContinue({
      blocked: true,
      job_kind: 'ingest',
      chapter_number: 12,
      requires_manual_retry: true,
      message: 'failed',
    }, 12)).toBe(true)
  })

  it('does not block when halt is on a non-latest chapter', () => {
    expect(isLatestIngestHaltBlockingContinue({
      blocked: true,
      job_kind: 'ingest',
      chapter_number: 5,
      requires_manual_retry: true,
    }, 12)).toBe(false)
  })

  it('does not block when job_kind is delete', () => {
    expect(isLatestIngestHaltBlockingContinue({
      blocked: true,
      job_kind: 'delete',
      chapter_number: 12,
      requires_manual_retry: true,
    }, 12)).toBe(false)
  })

  it('does not block when gate is open', () => {
    expect(isLatestIngestHaltBlockingContinue(null, 12)).toBe(false)
    expect(isLatestIngestHaltBlockingContinue({ blocked: false }, 12)).toBe(false)
  })
})

describe('isGraphitiLatestIngestHaltedError', () => {
  it('detects 409 with reason_code on detail', () => {
    const err = new ApiError(409, 'HTTP 409', {
      detail: {
        reason_code: GRAPHITI_LATEST_INGEST_HALTED,
        requires_manual_retry: true,
        chapter_number: 3,
      },
      code: GRAPHITI_LATEST_INGEST_HALTED,
    })
    expect(isGraphitiLatestIngestHaltedError(err)).toBe(true)
  })

  it('rejects other statuses/codes', () => {
    expect(isGraphitiLatestIngestHaltedError(new ApiError(400, 'HTTP 400', {
      detail: { reason_code: GRAPHITI_LATEST_INGEST_HALTED },
    }))).toBe(false)
    expect(isGraphitiLatestIngestHaltedError(new ApiError(409, 'HTTP 409', {
      code: 'other',
      detail: { reason_code: 'other' },
    }))).toBe(false)
  })
})
