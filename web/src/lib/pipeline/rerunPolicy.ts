import type { PipelineCheckpointResponse, PipelineRun } from '@/types/pipeline'

export type RerunReasonCode =
  | 'UNSUPPORTED'
  | 'RERUN_IN_FLIGHT'
  | 'RERUN_NOT_ALLOWED'
  | 'CHAPTER_DELETED'
  | 'MISSING_CONTEXT'

export type RerunEvaluation = {
  allowed: boolean
  reasonCode?: RerunReasonCode
  reasonMessage: string
}

const IN_FLIGHT = new Set(['queued', 'running', 'started', 'starting', 'not_started'])
const RERUN_STATUSES = new Set(['failed', 'missing', 'stale', 'failure', 'error'])

function lower(s: string | null | undefined): string {
  return (s ?? '').toLowerCase()
}

export function evaluateClientRerun(
  run: PipelineRun | undefined | null,
  checkpointSummary?: PipelineCheckpointResponse | null,
): RerunEvaluation {
  if (!run) {
    return { allowed: false, reasonCode: 'MISSING_CONTEXT', reasonMessage: '未选择运行' }
  }
  if (run.asset_kind !== 'graphiti') {
    return {
      allowed: false,
      reasonCode: 'UNSUPPORTED',
      reasonMessage: '仅 Graphiti 章节入图支持重跑',
    }
  }
  if (run.novel_id == null || run.chapter_number == null) {
    return {
      allowed: false,
      reasonCode: 'MISSING_CONTEXT',
      reasonMessage: '缺少 novel_id 或章节号，无法重跑',
    }
  }

  const cps = checkpointSummary ?? run.asset_checkpoints ?? null
  if (cps?.deleted) {
    return {
      allowed: false,
      reasonCode: 'CHAPTER_DELETED',
      reasonMessage: '章节已删除，不可重跑',
    }
  }

  const runStatus = lower(run.status)
  const jobStatus = lower(run.job_status)
  if (IN_FLIGHT.has(runStatus) || IN_FLIGHT.has(jobStatus)) {
    return {
      allowed: false,
      reasonCode: 'RERUN_IN_FLIGHT',
      reasonMessage: '运行排队中或执行中，请等待结束后再重跑',
    }
  }

  const runFailed =
    runStatus === 'failure' ||
    runStatus === 'failed' ||
    runStatus === 'error' ||
    jobStatus === 'failed' ||
    jobStatus === 'failure' ||
    jobStatus === 'error'

  const checkpoints = cps?.checkpoints ?? []
  const hasBadCheckpoint = checkpoints.some((c) => RERUN_STATUSES.has(lower(c.status)))
  const order = cps?.asset_order ?? []
  const missingInOrder =
    order.length > 0 &&
    order.some((key) => {
      const hit = checkpoints.find((c) => c.dagster_asset_key === key)
      return !hit || RERUN_STATUSES.has(lower(hit.status))
    })

  if (runFailed || hasBadCheckpoint || missingInOrder) {
    return { allowed: true, reasonMessage: '默认从失败/缺失 checkpoint 续跑（resume）' }
  }

  if (checkpoints.length > 0) {
    const allCompleted = order.length
      ? order.every((key) => {
          const hit = checkpoints.find((c) => c.dagster_asset_key === key)
          return hit && lower(hit.status) === 'completed'
        })
      : checkpoints.every((c) => lower(c.status) === 'completed')
    if (allCompleted && (runStatus === 'success' || runStatus === 'completed' || !runFailed)) {
      return {
        allowed: false,
        reasonCode: 'RERUN_NOT_ALLOWED',
        reasonMessage: '全部资产已完成且运行成功，本迭代不允许强制重跑',
      }
    }
  }

  if (runStatus === 'success' || runStatus === 'completed') {
    return {
      allowed: false,
      reasonCode: 'RERUN_NOT_ALLOWED',
      reasonMessage: '运行已成功完成，无需重跑',
    }
  }

  return { allowed: true, reasonMessage: '默认从失败/缺失 checkpoint 续跑（resume）' }
}

export function reasonMessageFromApiDetail(detail: unknown): string | null {
  if (detail == null) return null
  if (typeof detail === 'string') return detail
  if (typeof detail === 'object') {
    const d = detail as Record<string, unknown>
    if (typeof d.reason_message === 'string') return d.reason_message
    if (typeof d.message === 'string') return d.message
    if (typeof d.detail === 'string') return d.detail
  }
  return null
}
