import { useState, useMemo } from 'react'
import { useParams, useNavigate, useSearchParams } from 'react-router-dom'
import { Loader2, AlertCircle, ChevronRight, GitBranch, Play, RefreshCw, ArrowLeft } from 'lucide-react'
import { PageShell } from '@/components/layout/PageShell'
import { NovelShellLayout } from '@/components/novel-shell/NovelShellLayout'
import { NovelShellRail } from '@/components/novel-shell/NovelShellRail'
import { SurfaceCard } from '@/components/pipeline/SurfaceCard'
import { Tabs, TabsList, TabsTrigger, TabsContent } from '@/components/ui/tabs'
import { cn } from '@/lib/utils'
import { usePipelineAssets } from '@/hooks/pipeline/usePipelineAssets'
import { usePipelineJobs } from '@/hooks/pipeline/usePipelineJobs'
import { usePipelineRuns } from '@/hooks/pipeline/usePipelineRuns'
import { usePipelineCheckpoints } from '@/hooks/pipeline/usePipelineCheckpoints'
import { useTriggerPipelineRun } from '@/hooks/pipeline/useTriggerPipelineRun'
import { useRunEvents } from '@/hooks/pipeline/useRunEvents'
import type {
  AssetNode,
  PipelineJob,
  PipelineRun,
  PipelineEvent,
  PipelineCheckpointResponse,
  PipelineFreshness,
  TriggerRunResponse,
} from '@/types/pipeline'

/* ── helpers ── */

function shortHash(id: string): string {
  return id.length > 8 ? id.slice(0, 8) : id
}

/** Status → dot + label color, aligned to ux/pipeline-viewer/prototype.html semantics. */
function statusDotClass(status: string): string {
  const s = status.toLowerCase()
  if (s === 'success' || s === 'completed') return 'bg-[hsl(var(--nw-accent-green))]'
  if (s === 'running' || s === 'started' || s === 'starting') return 'bg-[hsl(var(--accent))]'
  if (s === 'failure' || s === 'failed' || s === 'error') return 'bg-[hsl(var(--nw-accent-red))]'
  return 'bg-[hsl(var(--nw-accent-amber))]'
}

function statusBadgeClass(status: string): string {
  const s = status.toLowerCase()
  if (s === 'success' || s === 'completed') return 'bg-[hsl(var(--nw-accent-green)/0.15)] text-[hsl(var(--nw-accent-green))]'
  if (s === 'running' || s === 'started' || s === 'starting') return 'bg-[hsl(var(--accent)/0.15)] text-[hsl(var(--accent))]'
  if (s === 'failure' || s === 'failed' || s === 'error') return 'bg-[hsl(var(--nw-accent-red)/0.15)] text-[hsl(var(--nw-accent-red))]'
  return 'bg-[hsl(var(--nw-accent-amber)/0.15)] text-[hsl(var(--nw-accent-amber))]'
}

function statusLabel(status: string): string {
  const s = status.toLowerCase()
  if (s === 'success' || s === 'completed') return '成功'
  if (s === 'running' || s === 'started' || s === 'starting') return '运行中'
  if (s === 'failure' || s === 'failed' || s === 'error') return '失败'
  if (s === 'queued') return '排队中'
  if (s === 'stale') return '已失效'
  if (s === 'skipped') return '已跳过'
  return '未完成'
}

function stepBorderClass(status: string): string {
  const s = status.toLowerCase()
  if (s === 'step_success' || s === 'asset_materialization') return 'border-l-[hsl(var(--nw-accent-green))]'
  if (s === 'step_failure') return 'border-l-[hsl(var(--nw-accent-red))]'
  if (s === 'step_start') return 'border-l-[hsl(var(--accent))]'
  return 'border-l-[hsl(var(--nw-accent-amber))]'
}

function formatDuration(start: number | null, end: number | null): string {
  if (!start) return '-'
  const endTime = end ?? Date.now() / 1000
  const seconds = Math.max(0, endTime - start)
  if (seconds < 1) return '<1s'
  if (seconds < 60) return `${seconds.toFixed(1)}s`
  const mins = Math.floor(seconds / 60)
  const secs = Math.floor(seconds % 60)
  return `${mins}m ${secs}s`
}

function formatTimestamp(ts: number | null): string {
  if (!ts) return '-'
  return new Date(ts * 1000).toLocaleString()
}

function eventStepLabel(event: PipelineEvent): string {
  return event.step_key || event.asset_key || event.type.toLowerCase().replace(/_/g, ' ')
}

function assetKeyLabel(value: string | null | undefined): string {
  if (!value) return '-'
  return value.split('/').pop() || value
}

function versionLabel(value: string | null | undefined): string {
  if (!value) return '-'
  return value.length > 12 ? `${value.slice(0, 12)}…` : value
}

function freshnessLabel(freshness: PipelineFreshness | null | undefined): string {
  if (freshness == null) return '-'
  if (typeof freshness === 'boolean') return freshness ? 'Fresh' : 'Stale'
  if (typeof freshness === 'string') return freshness
  if (freshness.status) return freshness.status
  if (freshness.is_fresh != null) return freshness.is_fresh ? 'Fresh' : 'Stale'
  return freshness.reason || '-'
}

/* ── shared skeleton ── */

function SkeletonRows({ count = 4 }: { count?: number }) {
  return (
    <div className="flex flex-col gap-2">
      {Array.from({ length: count }).map((_, i) => (
        <div
          key={i}
          className="flex items-center gap-3 rounded-[var(--nw-radius-btn)] border border-[hsl(var(--nw-border-subtle))] bg-[hsl(var(--nw-surface))] px-4 py-3 animate-pulse"
        >
          <span className="h-2 w-2 shrink-0 rounded-full bg-[hsl(var(--nw-border-subtle))]" />
          <span className="h-3 flex-1 rounded bg-[hsl(var(--nw-border-subtle)/0.7)]" />
          <span className="h-3 w-16 rounded bg-[hsl(var(--nw-border-subtle)/0.5)]" />
        </div>
      ))}
    </div>
  )
}

function ErrorCard({ message }: { message: string }) {
  return (
    <SurfaceCard className="p-6">
      <div className="flex items-center gap-2 text-sm text-[hsl(var(--nw-accent-red))]">
        <AlertCircle size={16} />
        {message}
      </div>
    </SurfaceCard>
  )
}

/* ── sub-views ── */

function AssetLineageView({ nodes, isLoading, error }: {
  nodes: AssetNode[] | undefined
  isLoading: boolean
  error: Error | null
}) {
  const grouped = useMemo(() => {
    if (!nodes) return new Map<string, AssetNode[]>()
    const map = new Map<string, AssetNode[]>()
    for (const n of nodes) {
      const g = n.group_name || 'default'
      const arr = map.get(g) ?? []
      arr.push(n)
      map.set(g, arr)
    }
    return map
  }, [nodes])

  if (isLoading) return <SkeletonRows count={3} />
  if (error) return <ErrorCard message={`Failed to load assets: ${error.message}`} />

  if (!nodes || nodes.length === 0) {
    return (
      <SurfaceCard className="flex flex-col items-center gap-3 px-6 py-12 text-center">
        <GitBranch size={32} className="text-[hsl(var(--nw-text-tertiary))]" />
        <div className="text-sm font-medium text-[hsl(var(--nw-text-primary))]">暂无资产定义</div>
        <div className="text-xs text-[hsl(var(--nw-text-secondary))]">在流水线配置中添加资产定义后，谱系将展示在此。</div>
      </SurfaceCard>
    )
  }

  return (
    <div className="flex flex-col gap-6">
      {[...grouped.entries()].map(([group, assets]) => (
        <SurfaceCard key={group} className="p-5">
          <div className="mb-4 flex items-center gap-2">
            <GitBranch size={16} className="text-[hsl(var(--nw-text-secondary))]" />
            <span className="text-xs font-semibold uppercase tracking-wide text-[hsl(var(--nw-text-secondary))]">
              {group}
            </span>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {assets.map((node) => (
              <AssetNodeCard key={node.key} node={node} />
            ))}
          </div>
        </SurfaceCard>
      ))}
    </div>
  )
}

function WorkflowListView({
  jobs,
  isLoading,
  error,
}: {
  jobs: PipelineJob[] | undefined
  isLoading: boolean
  error: Error | null
}) {
  if (isLoading) return <SkeletonRows count={4} />
  if (error) return <ErrorCard message={`Failed to load workflows: ${error.message}`} />

  if (!jobs || jobs.length === 0) {
    return (
      <SurfaceCard className="flex flex-col items-center gap-3 px-6 py-12 text-center">
        <GitBranch size={32} className="text-[hsl(var(--nw-text-tertiary))]" />
        <div className="text-sm font-medium text-[hsl(var(--nw-text-primary))]">暂无 workflow 注册</div>
        <div className="text-xs text-[hsl(var(--nw-text-secondary))]">Dagster jobs 注册后，会在这里列出对应 workflow 与资产范围。</div>
      </SurfaceCard>
    )
  }

  return (
    <div className="grid gap-3 md:grid-cols-2">
      {jobs.map((job) => (
        <SurfaceCard key={job.name} className="flex flex-col gap-3 p-4">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="text-xs text-[hsl(var(--nw-text-secondary))]">Workflow</div>
              <div className="truncate font-mono text-sm font-medium text-[hsl(var(--nw-text-primary))]">
                {job.name}
              </div>
            </div>
            <span className="rounded-full bg-[hsl(var(--accent)/0.12)] px-2 py-1 text-[11px] font-medium text-[hsl(var(--accent))]">
              {job.asset_selection.length} assets
            </span>
          </div>
          <div className="text-xs leading-relaxed text-[hsl(var(--nw-text-secondary))]">
            {job.description || 'No description'}
          </div>
          <div className="flex flex-wrap gap-1.5">
            {job.asset_selection.map((assetKey) => (
              <code
                key={assetKey}
                className="rounded bg-[hsl(var(--nw-surface-hover))] px-1.5 py-0.5 text-[11px]"
              >
                {assetKey}
              </code>
            ))}
          </div>
        </SurfaceCard>
      ))}
    </div>
  )
}

function AssetNodeCard({ node }: { node: AssetNode }) {
  const isRoot = node.parents.length === 0
  const isLeaf = node.children.length === 0

  return (
    <SurfaceCard className="flex flex-col gap-1.5 p-3">
      <div className="flex items-center gap-1.5">
        <span
          className={cn(
            'inline-flex h-1.5 w-1.5 shrink-0 justify-center rounded-full',
            isRoot
              ? 'bg-[hsl(var(--nw-accent-green))]'
              : isLeaf
                ? 'bg-[hsl(var(--accent))]'
                : 'bg-[hsl(var(--nw-accent-amber))]',
          )}
        />
        <span className="truncate font-mono text-sm font-medium text-[hsl(var(--nw-text-primary))]">
          {node.key}
        </span>
      </div>
      {node.parents.length > 0 && (
        <div className="text-xs text-[hsl(var(--nw-text-secondary))]">
          <span className="opacity-60">depends on </span>
          {node.parents.map((p, i) => (
            <span key={p}>
              <code className="rounded bg-[hsl(var(--nw-surface-hover))] px-1 py-0.5 text-[11px]">{p.split('/').pop()}</code>
              {i < node.parents.length - 1 && ', '}
            </span>
          ))}
        </div>
      )}
      {node.children.length > 0 && (
        <div className="text-xs text-[hsl(var(--nw-text-secondary))]">
          <span className="opacity-60">produces </span>
          {node.children.map((c, i) => (
            <span key={c}>
              <code className="rounded bg-[hsl(var(--nw-surface-hover))] px-1 py-0.5 text-[11px]">{c.split('/').pop()}</code>
              {i < node.children.length - 1 && ', '}
            </span>
          ))}
        </div>
      )}
    </SurfaceCard>
  )
}

function RunsTableView({
  runs,
  isLoading,
  error,
  selectedRunId,
  onSelectRun,
}: {
  runs: PipelineRun[] | undefined
  isLoading: boolean
  error: Error | null
  selectedRunId: string | null
  onSelectRun: (runId: string) => void
}) {
  if (isLoading) return <SkeletonRows count={5} />
  if (error) return <ErrorCard message={`Failed to load runs: ${error.message}`} />

  if (!runs || runs.length === 0) {
    return (
      <SurfaceCard className="flex flex-col items-center gap-3 px-6 py-12 text-center">
        <div className="flex h-12 w-12 items-center justify-center rounded-full bg-[hsl(var(--nw-surface-hover))]">
          <Play size={20} className="text-[hsl(var(--nw-text-tertiary))]" />
        </div>
        <div className="text-sm font-medium text-[hsl(var(--nw-text-primary))]">暂无运行记录</div>
        <div className="text-xs text-[hsl(var(--nw-text-secondary))]">流水线尚未执行任何任务，触发运行后将展示在此。</div>
      </SurfaceCard>
    )
  }

  return (
    <SurfaceCard className="overflow-hidden">
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-[hsl(var(--nw-border-subtle))] text-left text-[hsl(var(--nw-text-secondary))]">
              <th className="px-4 py-3 text-xs font-semibold">Run ID</th>
              <th className="px-4 py-3 text-xs font-semibold">Asset Kind</th>
              <th className="px-4 py-3 text-xs font-semibold">Chapter</th>
              <th className="px-4 py-3 text-xs font-semibold">Status</th>
              <th className="px-4 py-3 text-xs font-semibold">Duration</th>
              <th className="px-4 py-3 text-xs font-semibold">Started</th>
              <th className="w-8 px-4 py-3" />
            </tr>
          </thead>
          <tbody>
            {runs.map((run) => {
              const isSelected = run.run_id === selectedRunId
              return (
                <tr
                  key={run.run_id}
                  onClick={() => onSelectRun(run.run_id)}
                  className={cn(
                    'cursor-pointer border-b border-[hsl(var(--nw-border-subtle))] transition-colors',
                    isSelected
                      ? 'bg-[hsl(var(--nw-surface-active))]'
                      : 'hover:bg-[hsl(var(--nw-surface-hover))]',
                  )}
                >
                  <td className="px-4 py-2.5 font-mono text-xs text-[hsl(var(--nw-text-primary))]">
                    {shortHash(run.run_id)}
                  </td>
                  <td className="px-4 py-2.5">
                    <code className="rounded bg-[hsl(var(--nw-surface-hover))] px-1.5 py-0.5 text-xs">
                      {run.asset_kind || run.workflow_key || run.job_name || '-'}
                    </code>
                  </td>
                  <td className="px-4 py-2.5 text-xs text-[hsl(var(--nw-text-secondary))]">
                    {run.chapter_number ?? '-'}
                  </td>
                  <td className="px-4 py-2.5">
                    <span className="inline-flex items-center gap-1.5">
                      <span className={cn('h-2 w-2 rounded-full', statusDotClass(run.status))} />
                      <span
                        className={cn(
                          'inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium',
                          statusBadgeClass(run.status),
                        )}
                      >
                        {statusLabel(run.status)}
                      </span>
                    </span>
                  </td>
                  <td className="px-4 py-2.5 text-xs text-[hsl(var(--nw-text-secondary))]">
                    {formatDuration(run.start_time, run.end_time)}
                  </td>
                  <td className="px-4 py-2.5 text-xs text-[hsl(var(--nw-text-secondary))]">
                    {formatTimestamp(run.start_time)}
                  </td>
                  <td className="px-4 py-2.5">
                    <ChevronRight size={14} className="text-[hsl(var(--nw-text-tertiary))]" />
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </SurfaceCard>
  )
}

function RunDetailView({
  runId,
  events,
  eventsStatus,
  eventsError,
  run,
  checkpointSummary,
  onRerun,
  rerunPending,
  rerunError,
  rerunResult,
}: {
  runId: string | null
  events: PipelineEvent[]
  eventsStatus: ReturnType<typeof useRunEvents>['status']
  eventsError: string | null
  run: PipelineRun | undefined
  checkpointSummary: PipelineCheckpointResponse | null | undefined
  onRerun?: () => void
  rerunPending?: boolean
  rerunError?: string | null
  rerunResult?: TriggerRunResponse
}) {
  const steps = useMemo(() => {
    const map = new Map<string, PipelineEvent[]>()
    for (const e of events) {
      const key = e.step_key || e.asset_key || '__unknown__'
      const arr = map.get(key) ?? []
      arr.push(e)
      map.set(key, arr)
    }
    return map
  }, [events])

  const stepCount = steps.size
  const failureCount = events.filter((e) => e.type === 'STEP_FAILURE').length
  const successCount = events.filter((e) => e.type === 'STEP_SUCCESS').length
  const materializations = events.filter((e) => e.type === 'ASSET_MATERIALIZATION')
  const checkpointState = checkpointSummary?.checkpoints.find(
    (checkpoint) =>
      checkpoint.partition_key ||
      checkpoint.source_trigger_version ||
      checkpoint.materialized_data_version ||
      checkpoint.deleted != null ||
      checkpoint.freshness != null,
  )
  const statePartitionKey = checkpointSummary?.partition_key ?? checkpointState?.partition_key
  const stateSourceVersion =
    checkpointSummary?.source_trigger_version ?? checkpointState?.source_trigger_version
  const stateMaterializedVersion =
    checkpointSummary?.materialized_data_version ?? checkpointState?.materialized_data_version
  const stateDeleted = checkpointSummary?.deleted ?? checkpointState?.deleted
  const stateFreshness = checkpointSummary?.freshness ?? checkpointState?.freshness
  const hasStateMetadata = Boolean(
    checkpointSummary?.state_source ||
      statePartitionKey ||
      stateSourceVersion ||
      stateMaterializedVersion ||
      stateDeleted != null ||
      stateFreshness != null,
  )

  if (!runId) {
    return (
      <SurfaceCard className="flex flex-col items-center gap-2 px-6 py-16 text-center">
        <div className="text-sm font-medium text-[hsl(var(--nw-text-primary))]">未选择运行</div>
        <div className="text-xs text-[hsl(var(--nw-text-secondary))]">从「运行列表」选择一条运行以查看详情。</div>
      </SurfaceCard>
    )
  }

  return (
    <div className="flex flex-col gap-4">
      {/* Header card */}
      <SurfaceCard className="p-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex flex-wrap items-center gap-3">
            <div>
              <div className="text-xs text-[hsl(var(--nw-text-secondary))]">Run</div>
              <div className="font-mono text-sm font-medium text-[hsl(var(--nw-text-primary))]">
                {shortHash(runId)}
              </div>
            </div>
            {run && (
              <>
                <div>
                  <div className="text-xs text-[hsl(var(--nw-text-secondary))]">Status</div>
                  <span
                    className={cn(
                      'inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-xs font-medium',
                      statusBadgeClass(run.status),
                    )}
                  >
                    <span className={cn('h-2 w-2 rounded-full', statusDotClass(run.status))} />
                    {statusLabel(run.status)}
                  </span>
                </div>
                {run.asset_kind && (
                  <div>
                    <div className="text-xs text-[hsl(var(--nw-text-secondary))]">Asset Kind</div>
                    <code className="rounded bg-[hsl(var(--nw-surface-hover))] px-1.5 py-0.5 text-xs">
                      {run.asset_kind}
                    </code>
                  </div>
                )}
                {run.chapter_number != null && (
                  <div>
                    <div className="text-xs text-[hsl(var(--nw-text-secondary))]">Chapter</div>
                    <div className="text-sm text-[hsl(var(--nw-text-primary))]">
                      第 {run.chapter_number} 章
                    </div>
                  </div>
                )}
                <div>
                  <div className="text-xs text-[hsl(var(--nw-text-secondary))]">Duration</div>
                  <div className="text-sm text-[hsl(var(--nw-text-primary))]">
                    {formatDuration(run.start_time, run.end_time)}
                  </div>
                </div>
              </>
            )}
            <div>
              <div className="text-xs text-[hsl(var(--nw-text-secondary))]">Progress</div>
              <div className="font-mono text-sm text-[hsl(var(--nw-text-primary))]">
                {stepCount > 0 ? `${successCount} / ${stepCount} steps` : '-'}
              </div>
            </div>
            {run?.resume_from_asset && (
              <div>
                <div className="text-xs text-[hsl(var(--nw-text-secondary))]">恢复起点</div>
                <code className="rounded bg-[hsl(var(--nw-surface-hover))] px-1.5 py-0.5 text-xs">
                  {assetKeyLabel(run.resume_from_asset)}
                </code>
              </div>
            )}
            {run?.last_failed_asset && (
              <div>
                <div className="text-xs text-[hsl(var(--nw-text-secondary))]">最后失败资产</div>
                <code className="rounded bg-[hsl(var(--nw-surface-hover))] px-1.5 py-0.5 text-xs text-[hsl(var(--nw-accent-red))]">
                  {assetKeyLabel(run.last_failed_asset)}
                </code>
              </div>
            )}
          </div>
          {onRerun && (
            <div className="flex flex-col items-end gap-1">
              <button
                type="button"
                onClick={onRerun}
                disabled={Boolean(rerunPending)}
                className="inline-flex items-center gap-1.5 rounded-[var(--nw-radius-btn)] border border-[hsl(var(--border))] bg-[hsl(var(--accent))] px-3 py-1.5 text-xs font-medium text-[hsl(var(--accent-foreground))] transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {rerunPending ? <Loader2 size={14} className="animate-spin" /> : <Play size={14} />}
                {rerunPending ? '重跑中…' : '重跑本章'}
              </button>
              <div className="max-w-[16rem] text-right text-[11px] text-[hsl(var(--nw-text-secondary))]">
                默认从失败/缺失 checkpoint 续跑（resume）
              </div>
              {rerunError && (
                <div className="max-w-[16rem] text-right text-[11px] text-[hsl(var(--nw-accent-red))]">
                  {rerunError}
                </div>
              )}
              {rerunResult?.status?.toLowerCase() === 'queued' && !rerunResult.run_id && (
                <div className="max-w-[18rem] text-right text-[11px] text-[hsl(var(--nw-accent-amber))]">
                  重跑请求已排队
                  {rerunResult.request_id ? ` · request ${rerunResult.request_id}` : ''}
                  {rerunResult.event_id != null ? ` · event ${rerunResult.event_id}` : ''}
                </div>
              )}
            </div>
          )}
        </div>

        {stepCount > 0 && (
          <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-[hsl(var(--nw-surface-hover))]">
            <div
              className="h-full rounded-full transition-all duration-500"
              style={{
                width: `${Math.round((successCount / stepCount) * 100)}%`,
                backgroundColor:
                  failureCount > 0
                    ? 'hsl(var(--nw-accent-red))'
                    : eventsStatus === 'complete'
                      ? 'hsl(var(--nw-accent-green))'
                      : 'hsl(var(--accent))',
              }}
            />
          </div>
        )}

        {eventsStatus === 'loading' && (
          <div className="mt-2 flex items-center gap-2 text-sm text-[hsl(var(--nw-text-secondary))]">
            <Loader2 size={14} className="animate-spin" />
            Connecting...
          </div>
        )}
        {eventsStatus === 'streaming' && (
          <div className="mt-2 flex items-center gap-2 text-sm text-[hsl(var(--accent))]">
            <Loader2 size={14} className="animate-spin" />
            Streaming events...
          </div>
        )}
        {eventsStatus === 'complete' && (
          <div className="mt-2 text-sm text-[hsl(var(--nw-accent-green))]">All events received</div>
        )}
        {eventsError && (
          <div className="mt-2 flex items-center gap-2 text-sm text-[hsl(var(--nw-accent-red))]">
            <AlertCircle size={14} />
            {eventsError}
          </div>
        )}
      </SurfaceCard>

      {checkpointSummary && checkpointSummary.checkpoints.length > 0 && (
        <SurfaceCard className="p-4">
          <div className="mb-3 flex items-center justify-between gap-3">
            <div>
              <h3 className="text-sm font-medium text-[hsl(var(--nw-text-primary))]">Checkpoint Summary</h3>
              <p className="text-xs text-[hsl(var(--nw-text-secondary))]">
                展示当前章节每个 Dagster asset 的 checkpoint 状态。
              </p>
            </div>
            {run?.skipped_assets && run.skipped_assets.length > 0 && (
              <div className="text-xs text-[hsl(var(--nw-text-secondary))]">
                跳过 {run.skipped_assets.length} 个已完成资产
              </div>
            )}
          </div>
          {hasStateMetadata && (
            <dl className="mb-3 grid grid-cols-1 gap-2 rounded-[var(--nw-radius-btn)] bg-[hsl(var(--nw-surface-hover))] p-3 text-xs sm:grid-cols-2 lg:grid-cols-5">
              <div>
                <dt className="text-[hsl(var(--nw-text-secondary))]">State Source</dt>
                <dd className="font-mono text-[hsl(var(--nw-text-primary))]">
                  {checkpointSummary.state_source || 'legacy'}
                </dd>
              </div>
              <div>
                <dt className="text-[hsl(var(--nw-text-secondary))]">Partition</dt>
                <dd className="font-mono text-[hsl(var(--nw-text-primary))]">
                  {statePartitionKey || '-'}
                </dd>
              </div>
              <div>
                <dt className="text-[hsl(var(--nw-text-secondary))]">Source Version</dt>
                <dd
                  className="font-mono text-[hsl(var(--nw-text-primary))]"
                  title={stateSourceVersion || undefined}
                >
                  {versionLabel(stateSourceVersion)}
                </dd>
              </div>
              <div>
                <dt className="text-[hsl(var(--nw-text-secondary))]">Materialized Version</dt>
                <dd
                  className="font-mono text-[hsl(var(--nw-text-primary))]"
                  title={stateMaterializedVersion || undefined}
                >
                  {versionLabel(stateMaterializedVersion)}
                </dd>
              </div>
              <div>
                <dt className="text-[hsl(var(--nw-text-secondary))]">Freshness</dt>
                <dd className="text-[hsl(var(--nw-text-primary))]">
                  {stateDeleted ? 'Deleted' : freshnessLabel(stateFreshness)}
                </dd>
              </div>
            </dl>
          )}
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-5">
            {checkpointSummary.asset_order.map((assetKey) => {
              const checkpoint = checkpointSummary.checkpoints.find((item) => item.dagster_asset_key === assetKey)
              const status = checkpoint?.status ?? 'missing'
              const isSkipped = run?.skipped_assets?.includes(assetKey) ?? false
              const displayStatus = isSkipped && status === 'completed' ? 'skipped' : status
              return (
                <SurfaceCard key={assetKey} className="p-3">
                  <div className="mb-2 flex items-center gap-2">
                    <span className={cn('h-2 w-2 rounded-full', statusDotClass(displayStatus))} />
                    <span className="font-mono text-xs font-medium text-[hsl(var(--nw-text-primary))]">
                      {assetKeyLabel(assetKey)}
                    </span>
                  </div>
                  <div className="mb-2">
                    <span
                      className={cn(
                        'inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium',
                        statusBadgeClass(displayStatus),
                      )}
                    >
                      {statusLabel(displayStatus)}
                    </span>
                  </div>
                  <dl className="space-y-1 text-xs">
                    <div className="flex justify-between gap-2">
                      <dt className="text-[hsl(var(--nw-text-secondary))]">Attempts</dt>
                      <dd className="font-mono text-[hsl(var(--nw-text-primary))]">
                        {checkpoint?.attempt_count ?? 0}
                      </dd>
                    </div>
                    {checkpoint?.output?.serializer && (
                      <div className="flex justify-between gap-2">
                        <dt className="text-[hsl(var(--nw-text-secondary))]">Serializer</dt>
                        <dd className="font-mono text-[hsl(var(--nw-text-primary))]">
                          {checkpoint.output.serializer}
                        </dd>
                      </div>
                    )}
                    {checkpoint?.partition_key && (
                      <div className="flex justify-between gap-2">
                        <dt className="text-[hsl(var(--nw-text-secondary))]">Partition</dt>
                        <dd className="font-mono text-[hsl(var(--nw-text-primary))]">
                          {checkpoint.partition_key}
                        </dd>
                      </div>
                    )}
                    {(checkpoint?.source_trigger_version || checkpoint?.materialized_data_version) && (
                      <div className="flex justify-between gap-2">
                        <dt className="text-[hsl(var(--nw-text-secondary))]">Version</dt>
                        <dd
                          className="font-mono text-[hsl(var(--nw-text-primary))]"
                          title={
                            checkpoint.materialized_data_version ||
                            checkpoint.source_trigger_version ||
                            undefined
                          }
                        >
                          {versionLabel(
                            checkpoint.materialized_data_version ||
                              checkpoint.source_trigger_version,
                          )}
                        </dd>
                      </div>
                    )}
                    {checkpoint?.freshness != null && (
                      <div className="flex justify-between gap-2">
                        <dt className="text-[hsl(var(--nw-text-secondary))]">Freshness</dt>
                        <dd className="text-[hsl(var(--nw-text-primary))]">
                          {checkpoint.deleted ? 'Deleted' : freshnessLabel(checkpoint.freshness)}
                        </dd>
                      </div>
                    )}
                    {checkpoint?.error && (
                      <div className="pt-1 text-[hsl(var(--nw-accent-red))]">{checkpoint.error}</div>
                    )}
                  </dl>
                </SurfaceCard>
              )
            })}
          </div>
        </SurfaceCard>
      )}

      {materializations.length > 0 && (
        <SurfaceCard className="p-4">
          <h3 className="mb-3 text-sm font-medium text-[hsl(var(--nw-text-primary))]">Outputs</h3>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {materializations.map((m, i) => (
              <SurfaceCard key={`${m.step_key}-${i}`} className="p-3">
                <div className="mb-1.5 font-mono text-xs text-[hsl(var(--nw-text-secondary))]">
                  {eventStepLabel(m)}
                </div>
                {m.metadata && Object.keys(m.metadata).length > 0 ? (
                  <dl className="space-y-1">
                    {Object.entries(m.metadata).map(([k, v]) => (
                      <div key={k} className="flex justify-between gap-2 text-xs">
                        <dt className="truncate text-[hsl(var(--nw-text-secondary))]">{k}</dt>
                        <dd className="font-mono text-[hsl(var(--nw-text-primary))]">
                          {typeof v === 'object' ? JSON.stringify(v) : String(v)}
                        </dd>
                      </div>
                    ))}
                  </dl>
                ) : (
                  <div className="text-xs text-[hsl(var(--nw-text-secondary))]">No metadata</div>
                )}
              </SurfaceCard>
            ))}
          </div>
        </SurfaceCard>
      )}

      {events.length > 0 && (
        <SurfaceCard className="p-4">
          <h3 className="mb-3 text-sm font-medium text-[hsl(var(--nw-text-primary))]">
            Events ({events.length})
          </h3>
          <div className="flex flex-col gap-1.5">
            {events.map((event, i) => (
              <div
                key={i}
                className={cn(
                  'flex items-center gap-3 border-l-2 bg-[hsl(var(--nw-surface-hover))] px-3 py-2 text-xs',
                  stepBorderClass(event.type),
                )}
              >
                <span className="w-16 shrink-0 font-mono text-[10px] text-[hsl(var(--nw-text-secondary))]">
                  {formatTimestamp(event.timestamp)}
                </span>
                <span
                  className={cn(
                    'inline-flex rounded px-1.5 py-0.5 text-[10px] font-medium',
                    statusBadgeClass(
                      event.type.includes('FAILURE')
                        ? 'failure'
                        : event.type.includes('SUCCESS')
                          ? 'success'
                          : event.type.includes('START')
                            ? 'running'
                            : 'queued',
                    ),
                  )}
                >
                  {event.type.replace(/_/g, ' ')}
                </span>
                <span className="truncate font-mono text-[hsl(var(--nw-text-primary))]">
                  {eventStepLabel(event)}
                </span>
                {event.message && (
                  <span className="hidden truncate text-[hsl(var(--nw-text-secondary))] sm:inline">
                    {event.message}
                  </span>
                )}
              </div>
            ))}
          </div>
        </SurfaceCard>
      )}
    </div>
  )
}

/* ── page ── */

export function PipelinePage() {
  const { novelId } = useParams<{ novelId: string }>()
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const [activeTab, setActiveTab] = useState('runs')
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null)

  const novelIdNum = novelId ? Number(novelId) : undefined
  const fromPath = searchParams.get('from')
  const studioPath = fromPath && fromPath.startsWith('/novel/')
    ? fromPath
    : (novelId ? `/novel/${novelId}` : '/library')

  const {
    data: assetsData,
    isLoading: assetsLoading,
    error: assetsError,
  } = usePipelineAssets()
  const {
    data: jobsData,
    isLoading: jobsLoading,
    error: jobsError,
  } = usePipelineJobs()

  const {
    data: runsData,
    isLoading: runsLoading,
    error: runsError,
    refetch: refetchRuns,
  } = usePipelineRuns(novelIdNum !== undefined ? { novel_id: novelIdNum } : undefined)

  const {
    events,
    status: eventsStatus,
    error: eventsError,
  } = useRunEvents(selectedRunId)

  const triggerRun = useTriggerPipelineRun()

  const selectedRun = useMemo(
    () => runsData?.runs?.find((r) => r.run_id === selectedRunId) ?? undefined,
    [runsData, selectedRunId],
  )
  const {
    data: fetchedCheckpointSummary,
  } = usePipelineCheckpoints({
    novel_id: selectedRun?.novel_id ?? undefined,
    chapter_number: selectedRun?.chapter_number ?? undefined,
  })
  const selectedCheckpointSummary =
    selectedRun?.asset_checkpoints ?? fetchedCheckpointSummary ?? null

  const canRerunSelected =
    selectedRun != null &&
    selectedRun.novel_id != null &&
    Boolean(selectedRun.asset_kind) &&
    selectedRun.chapter_number != null

  function handleSelectRun(runId: string) {
    setSelectedRunId(runId)
    setActiveTab('detail')
  }

  function handleTabChange(value: string) {
    setActiveTab(value)
    if (value !== 'detail') {
      setSelectedRunId(null)
    }
  }

  function handleRerunSelectedChapter() {
    if (!canRerunSelected || !selectedRun?.novel_id || !selectedRun.asset_kind) return
    triggerRun.mutate(
      {
        asset_kind: selectedRun.asset_kind,
        novel_id: selectedRun.novel_id,
        chapter_number: selectedRun.chapter_number ?? undefined,
      },
      {
        onSuccess: (data) => {
          if (data.run_id) {
            setSelectedRunId(data.run_id)
            setActiveTab('detail')
          }
          void refetchRuns()
        },
      },
    )
  }

  return (
    <PageShell
      className="h-screen"
      navbarProps={{ position: 'static' }}
      mainClassName="overflow-hidden"
    >
      <NovelShellLayout className="px-12 py-10">
        {/* Left rail */}
        <NovelShellRail className="w-56 pr-6">
          <div className="flex h-full flex-col gap-2">
            <button
              type="button"
              onClick={() => navigate(studioPath)}
              className="inline-flex items-center gap-1.5 self-start rounded-[var(--nw-radius-btn)] px-2 py-1.5 text-sm text-[hsl(var(--nw-text-secondary))] transition-colors hover:bg-[hsl(var(--nw-surface-hover))] hover:text-[hsl(var(--nw-text-primary))]"
            >
              <ArrowLeft size={14} />
              返回 Studio
            </button>
            <div className="mt-2 flex items-center gap-2 px-2">
              <span className="inline-flex h-2 w-2 rounded-full bg-[hsl(var(--accent))]" />
              <span className="text-sm font-semibold text-[hsl(var(--nw-text-primary))]">流水线</span>
            </div>
            <p className="px-2 text-xs leading-relaxed text-[hsl(var(--nw-text-secondary))]">
              Dagster workflows、资产谱系、运行历史与实时执行进度。
            </p>
          </div>
        </NovelShellRail>

        {/* Main */}
        <main className="flex min-w-0 flex-1 flex-col gap-6 overflow-auto">
          <div className="flex items-center justify-between gap-4">
            <div className="flex flex-col gap-1">
              <h1 className="m-0 text-2xl font-bold text-[hsl(var(--nw-text-primary))]">
                {novelId ? `小说 #${novelId} 的流水线` : '流水线'}
              </h1>
              <p className="m-0 text-sm text-[hsl(var(--nw-text-secondary))]">
                Dagster workflows, asset lineage, run history, and live execution progress
              </p>
            </div>
            <button
              onClick={() => refetchRuns()}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm text-[hsl(var(--nw-text-secondary))] transition-colors hover:text-[hsl(var(--nw-text-primary))]"
            >
              <RefreshCw size={14} />
              Refresh
            </button>
          </div>

          <Tabs value={activeTab} onValueChange={handleTabChange} className="flex-1 min-h-0 flex flex-col">
            <div className="flex items-center gap-4 border-b border-[hsl(var(--nw-border-subtle))]">
              <TabsList className="bg-transparent p-0 h-auto gap-6">
                <TabsTrigger value="workflows" className="rounded-none border-b-2 border-transparent text-[hsl(var(--nw-text-secondary))] data-[state=active]:border-[hsl(var(--accent))] data-[state=active]:text-[hsl(var(--accent))]">
                  工作流
                  {jobsData?.jobs?.length ? (
                    <span className="ml-1.5 inline-flex h-5 items-center justify-center rounded-full bg-[hsl(var(--accent)/0.15)] px-1.5 text-[10px] font-medium text-[hsl(var(--accent))]">
                      {jobsData.jobs.length}
                    </span>
                  ) : null}
                </TabsTrigger>
                <TabsTrigger value="assets" className="rounded-none border-b-2 border-transparent text-[hsl(var(--nw-text-secondary))] data-[state=active]:border-[hsl(var(--accent))] data-[state=active]:text-[hsl(var(--accent))]">
                  资产谱系
                </TabsTrigger>
                <TabsTrigger value="runs" className="rounded-none border-b-2 border-transparent text-[hsl(var(--nw-text-secondary))] data-[state=active]:border-[hsl(var(--accent))] data-[state=active]:text-[hsl(var(--accent))]">
                  运行列表
                  {runsData?.runs?.length ? (
                    <span className="ml-1.5 inline-flex h-5 items-center justify-center rounded-full bg-[hsl(var(--accent)/0.15)] px-1.5 text-[10px] font-medium text-[hsl(var(--accent))]">
                      {runsData.runs.length}
                    </span>
                  ) : null}
                </TabsTrigger>
                <TabsTrigger value="detail" className="rounded-none border-b-2 border-transparent text-[hsl(var(--nw-text-secondary))] data-[state=active]:border-[hsl(var(--accent))] data-[state=active]:text-[hsl(var(--accent))]">
                  运行详情
                  {selectedRunId && (
                    <span className="ml-1.5 inline-flex h-5 items-center justify-center rounded-full bg-[hsl(var(--nw-accent-amber)/0.15)] px-1.5 text-[hsl(var(--nw-accent-amber))]">
                      <Play size={10} className="fill-current" />
                    </span>
                  )}
                </TabsTrigger>
              </TabsList>
            </div>

            <TabsContent value="workflows" className="mt-6">
              <WorkflowListView
                jobs={jobsData?.jobs}
                isLoading={jobsLoading}
                error={jobsError}
              />
            </TabsContent>

            <TabsContent value="assets" className="mt-6">
              <AssetLineageView
                nodes={assetsData?.nodes}
                isLoading={assetsLoading}
                error={assetsError}
              />
            </TabsContent>

            <TabsContent value="runs" className="mt-6">
              <RunsTableView
                runs={runsData?.runs}
                isLoading={runsLoading}
                error={runsError}
                selectedRunId={selectedRunId}
                onSelectRun={handleSelectRun}
              />
            </TabsContent>

            <TabsContent value="detail" className="mt-6">
              <RunDetailView
                runId={selectedRunId}
                events={events}
                eventsStatus={eventsStatus}
                eventsError={eventsError}
                run={selectedRun}
                checkpointSummary={selectedCheckpointSummary}
                onRerun={canRerunSelected ? handleRerunSelectedChapter : undefined}
                rerunPending={triggerRun.isPending}
                rerunError={
                  triggerRun.error
                    ? triggerRun.error instanceof Error
                      ? triggerRun.error.message
                      : String(triggerRun.error)
                    : null
                }
                rerunResult={triggerRun.data}
              />
            </TabsContent>
          </Tabs>
        </main>
      </NovelShellLayout>
    </PageShell>
  )
}
