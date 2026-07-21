// SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
// SPDX-License-Identifier: AGPL-3.0-only

import {
  GRAPHITI_LATEST_INGEST_HALTED,
  type GraphitiHaltState,
} from '@/types/api'
import { ApiError } from '@/services/apiClient'

export { GRAPHITI_LATEST_INGEST_HALTED }

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

/**
 * Whether Studio should block the continue primary CTA (R12):
 * latest-chapter **ingest** hard failure with novel gate still closed.
 * Non-latest / delete-only gates do not block continue.
 */
export function isLatestIngestHaltBlockingContinue(
  halt: GraphitiHaltState | null | undefined,
  latestChapterNumber: number | null | undefined,
): boolean {
  if (!halt?.blocked) return false
  if (halt.job_kind != null && halt.job_kind !== 'ingest') return false
  if (halt.requires_manual_retry === false) return false
  if (
    latestChapterNumber != null
    && halt.chapter_number != null
    && Number(halt.chapter_number) !== Number(latestChapterNumber)
  ) {
    return false
  }
  return true
}

/** True for 409 GRAPHITI_LATEST_INGEST_HALTED. Returns boolean (not a type predicate)
 * so callers that already narrowed to ApiError keep usable false-branch typing. */
export function isGraphitiLatestIngestHaltedError(err: unknown): boolean {
  if (!(err instanceof ApiError) || err.status !== 409) return false
  if (err.code === GRAPHITI_LATEST_INGEST_HALTED) return true
  if (isRecord(err.detail)) {
    const rc = err.detail.reason_code
    if (rc === GRAPHITI_LATEST_INGEST_HALTED) return true
    if (err.detail.code === GRAPHITI_LATEST_INGEST_HALTED) return true
  }
  return false
}

export function readGraphitiHaltChapterLabel(
  halt: GraphitiHaltState | null | undefined,
): string | null {
  if (halt?.chapter_number == null) return null
  return String(halt.chapter_number)
}
