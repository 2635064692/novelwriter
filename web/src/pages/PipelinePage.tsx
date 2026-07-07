import { useState, useMemo } from 'react'
import { Loader2, AlertCircle, ChevronRight, GitBranch, Play, RefreshCw } from 'lucide-react'
import { PageShell } from '@/components/layout/PageShell'
import { GlassCard } from '@/components/GlassCard'
import { Tabs, TabsList, TabsTrigger, TabsContent } from '@/components/ui/tabs'
import { cn } from '@/lib/utils'
import { usePipelineAssets } from '@/hooks/pipeline/usePipelineAssets'
import { usePipelineRuns } from '@/hooks/pipeline/usePipelineRuns'
import { useRunEvents } from '@/hooks/pipeline/useRunEvents'
import type { AssetNode, PipelineRun, PipelineEvent } from '@/types/pipeline'

/* ── helpers ── */

function shortHash(id: string): string {
  return id.length > 8 ? id.slice(0, 8) : id
}

function statusBgClass(status: string): string {
  const s = status.toLowerCase()
  if (s === 'success' || s === 'completed') return 'bg-[hsl(var(--color-status-confirmed)/0.15)] text-[hsl(var(--color-status-confirmed))]'
  if (s === 'running' || s === 'started' || s === 'starting') return 'bg-[hsl(var(--color-status-draft)/0.15)] text-[hsl(var(--color-status-draft))]'
  if (s === 'failure' || s === 'failed' || s === 'error') return 'bg-[hsl(var(--color-danger)/0.15)] text-[hsl(var(--color-danger))]'
  return 'bg-muted text-muted-foreground'
}

function stepBgClass(status: string): string {
  const s = status.toLowerCase()
  if (s === 'step_success' || s === 'asset_materialization') return 'border-l-[hsl(var(--color-status-confirmed))]'
  if (s === 'step_failure') return 'border-l-[hsl(var(--color-danger))]'
  if (s === 'step_start') return 'border-l-[hsl(var(--color-status-draft))]'
  return 'border-l-[hsl(var(--muted-foreground))]'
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

  if (isLoading) {
    return (
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        {[0, 1, 2, 3].map((i) => (
          <GlassCard key={i} className="h-28 animate-pulse" />
        ))}
      </div>
    )
  }

  if (error) {
    return (
      <GlassCard className="p-6">
        <div className="flex items-center gap-2 text-sm text-[hsl(var(--color-danger))]">
          <AlertCircle size={16} />
          Failed to load assets: {error.message}
        </div>
      </GlassCard>
    )
  }

  if (!nodes || nodes.length === 0) {
    return (
      <GlassCard className="p-12 text-center text-sm text-muted-foreground">
        No assets defined. Add asset definitions in the pipeline configuration.
      </GlassCard>
    )
  }

  return (
    <div className="flex flex-col gap-6">
      {[...grouped.entries()].map(([group, assets]) => (
        <GlassCard key={group} className="p-5">
          <div className="flex items-center gap-2 mb-4">
            <GitBranch size={16} className="text-muted-foreground" />
            <span className="text-sm font-medium text-muted-foreground uppercase tracking-wide">
              {group}
            </span>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {assets.map((node) => (
              <AssetNodeCard key={node.key} node={node} />
            ))}
          </div>
        </GlassCard>
      ))}
    </div>
  )
}

function AssetNodeCard({ node }: { node: AssetNode }) {
  const isRoot = node.parents.length === 0
  const isLeaf = node.children.length === 0

  return (
    <GlassCard variant="control" className="p-3 flex flex-col gap-1.5">
      <div className="flex items-center gap-1.5">
        <span
          className={cn(
            'inline-flex items-center justify-center w-1.5 h-1.5 rounded-full',
            isRoot
              ? 'bg-[hsl(var(--color-status-confirmed))]'
              : isLeaf
                ? 'bg-[hsl(var(--accent))]'
                : 'bg-[hsl(var(--color-status-draft))]',
          )}
        />
        <span className="text-sm font-mono font-medium text-foreground truncate">
          {node.key}
        </span>
      </div>
      {node.parents.length > 0 && (
        <div className="text-xs text-muted-foreground">
          <span className="opacity-60">depends on </span>
          {node.parents.map((p, i) => (
            <span key={p}>
              <code className="text-[11px] bg-muted px-1 py-0.5 rounded">{p.split('/').pop()}</code>
              {i < node.parents.length - 1 && ', '}
            </span>
          ))}
        </div>
      )}
      {node.children.length > 0 && (
        <div className="text-xs text-muted-foreground">
          <span className="opacity-60">produces </span>
          {node.children.map((c, i) => (
            <span key={c}>
              <code className="text-[11px] bg-muted px-1 py-0.5 rounded">{c.split('/').pop()}</code>
              {i < node.children.length - 1 && ', '}
            </span>
          ))}
        </div>
      )}
    </GlassCard>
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
  if (isLoading) {
    return (
      <GlassCard className="overflow-hidden">
        <div className="animate-pulse">
          {[0, 1, 2, 3, 4].map((i) => (
            <div key={i} className="h-12 border-b border-[var(--nw-glass-border)]" />
          ))}
        </div>
      </GlassCard>
    )
  }

  if (error) {
    return (
      <GlassCard className="p-6">
        <div className="flex items-center gap-2 text-sm text-[hsl(var(--color-danger))]">
          <AlertCircle size={16} />
          Failed to load runs: {error.message}
        </div>
      </GlassCard>
    )
  }

  if (!runs || runs.length === 0) {
    return (
      <GlassCard className="p-12 text-center text-sm text-muted-foreground">
        No pipeline runs found. Trigger a pipeline execution to see results here.
      </GlassCard>
    )
  }

  return (
    <GlassCard className="overflow-hidden">
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-[var(--nw-glass-border)] text-left text-muted-foreground">
              <th className="px-4 py-3 font-medium">Run ID</th>
              <th className="px-4 py-3 font-medium">Asset Kind</th>
              <th className="px-4 py-3 font-medium">Novel</th>
              <th className="px-4 py-3 font-medium">Chapter</th>
              <th className="px-4 py-3 font-medium">Status</th>
              <th className="px-4 py-3 font-medium">Duration</th>
              <th className="px-4 py-3 font-medium">Started</th>
              <th className="px-4 py-3 font-medium w-8" />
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
                    'border-b border-[var(--nw-glass-border)] cursor-pointer transition-colors',
                    isSelected
                      ? 'bg-[hsl(var(--accent)/0.08)]'
                      : 'hover:bg-[var(--nw-glass-bg-hover)]',
                  )}
                >
                  <td className="px-4 py-2.5 font-mono text-xs">
                    {shortHash(run.run_id)}
                  </td>
                  <td className="px-4 py-2.5">
                    <code className="text-xs bg-muted px-1.5 py-0.5 rounded">
                      {run.asset_kind || run.job_name || '-'}
                    </code>
                  </td>
                  <td className="px-4 py-2.5 text-xs">
                    {run.novel_id ?? '-'}
                  </td>
                  <td className="px-4 py-2.5 text-xs">
                    {run.chapter_number ?? '-'}
                  </td>
                  <td className="px-4 py-2.5">
                    <span
                      className={cn(
                        'inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium',
                        statusBgClass(run.status),
                      )}
                    >
                      {run.status}
                    </span>
                  </td>
                  <td className="px-4 py-2.5 text-xs text-muted-foreground">
                    {formatDuration(run.start_time, run.end_time)}
                  </td>
                  <td className="px-4 py-2.5 text-xs text-muted-foreground">
                    {formatTimestamp(run.start_time)}
                  </td>
                  <td className="px-4 py-2.5">
                    <ChevronRight size={14} className="text-muted-foreground" />
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </GlassCard>
  )
}

function RunDetailView({
  runId,
  events,
  eventsStatus,
  eventsError,
  run,
}: {
  runId: string | null
  events: PipelineEvent[]
  eventsStatus: ReturnType<typeof useRunEvents>['status']
  eventsError: string | null
  run: PipelineRun | undefined
}) {
  if (!runId) {
    return (
      <GlassCard className="p-12 text-center text-sm text-muted-foreground">
        Select a run from the Runs tab to view its details.
      </GlassCard>
    )
  }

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
  const failureCount = events.filter(
    (e) => e.type === 'STEP_FAILURE',
  ).length
  const successCount = events.filter(
    (e) => e.type === 'STEP_SUCCESS',
  ).length

  const materializations = events.filter(
    (e) => e.type === 'ASSET_MATERIALIZATION',
  )

  return (
    <div className="flex flex-col gap-4">
      {/* Header card */}
      <GlassCard className="p-4">
        <div className="flex items-center justify-between flex-wrap gap-3">
          <div>
            <div className="text-sm text-muted-foreground">Run</div>
            <div className="font-mono text-sm font-medium text-foreground">
              {shortHash(runId)}
            </div>
          </div>
          {run && (
            <>
              <div>
                <div className="text-sm text-muted-foreground">Status</div>
                <span
                  className={cn(
                    'inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium',
                    statusBgClass(run.status),
                  )}
                >
                  {run.status}
                </span>
              </div>
              {run.asset_kind && (
                <div>
                  <div className="text-sm text-muted-foreground">Asset Kind</div>
                  <code className="text-xs bg-muted px-1.5 py-0.5 rounded">
                    {run.asset_kind}
                  </code>
                </div>
              )}
              <div>
                <div className="text-sm text-muted-foreground">Duration</div>
                <div className="text-sm text-foreground">
                  {formatDuration(run.start_time, run.end_time)}
                </div>
              </div>
            </>
          )}
          <div>
            <div className="text-sm text-muted-foreground">Progress</div>
            <div className="text-sm text-foreground font-mono">
              {stepCount > 0
                ? `${successCount} / ${stepCount} steps`
                : '-'}
            </div>
          </div>
        </div>

        {/* Progress bar */}
        {stepCount > 0 && (
          <div className="mt-3 h-1.5 rounded-full bg-muted overflow-hidden">
            <div
              className="h-full rounded-full transition-all duration-500"
              style={{
                width: `${Math.round((successCount / stepCount) * 100)}%`,
                backgroundColor:
                  failureCount > 0
                    ? 'hsl(var(--color-danger))'
                    : eventsStatus === 'complete'
                      ? 'hsl(var(--color-status-confirmed))'
                      : 'hsl(var(--color-status-draft))',
              }}
            />
          </div>
        )}

        {/* Streaming status */}
        {eventsStatus === 'loading' && (
          <div className="mt-2 flex items-center gap-2 text-sm text-muted-foreground">
            <Loader2 size={14} className="animate-spin" />
            Connecting...
          </div>
        )}
        {eventsStatus === 'streaming' && (
          <div className="mt-2 flex items-center gap-2 text-sm text-[hsl(var(--color-status-draft))]">
            <Loader2 size={14} className="animate-spin" />
            Streaming events...
          </div>
        )}
        {eventsStatus === 'complete' && (
          <div className="mt-2 text-sm text-[hsl(var(--color-status-confirmed))]">
            All events received
          </div>
        )}
        {eventsError && (
          <div className="mt-2 flex items-center gap-2 text-sm text-[hsl(var(--color-danger))]">
            <AlertCircle size={14} />
            {eventsError}
          </div>
        )}
      </GlassCard>

      {/* Materialization outputs */}
      {materializations.length > 0 && (
        <GlassCard className="p-4">
          <h3 className="text-sm font-medium text-foreground mb-3">
            Outputs
          </h3>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {materializations.map((m, i) => (
              <GlassCard
                key={`${m.step_key}-${i}`}
                variant="control"
                className="p-3"
              >
                <div className="text-xs font-mono text-muted-foreground mb-1.5">
                  {eventStepLabel(m)}
                </div>
                {m.metadata && Object.keys(m.metadata).length > 0 ? (
                  <dl className="space-y-1">
                    {Object.entries(m.metadata).map(([k, v]) => (
                      <div key={k} className="flex justify-between gap-2 text-xs">
                        <dt className="text-muted-foreground truncate">{k}</dt>
                        <dd className="text-foreground font-mono">
                          {typeof v === 'object' ? JSON.stringify(v) : String(v)}
                        </dd>
                      </div>
                    ))}
                  </dl>
                ) : (
                  <div className="text-xs text-muted-foreground">
                    No metadata
                  </div>
                )}
              </GlassCard>
            ))}
          </div>
        </GlassCard>
      )}

      {/* Event timeline */}
      {events.length > 0 && (
        <GlassCard className="p-4">
          <h3 className="text-sm font-medium text-foreground mb-3">
            Events ({events.length})
          </h3>
          <div className="flex flex-col gap-1.5">
            {events.map((event, i) => (
              <div
                key={i}
                className={cn(
                  'flex items-center gap-3 px-3 py-2 text-xs border-l-2 bg-[var(--nw-glass-bg)]',
                  stepBgClass(event.type),
                )}
              >
                <span className="text-[10px] font-mono text-muted-foreground w-16 shrink-0">
                  {formatTimestamp(event.timestamp)}
                </span>
                <span
                  className={cn(
                    'inline-flex px-1.5 py-0.5 rounded text-[10px] font-medium',
                    statusBgClass(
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
                <span className="font-mono text-foreground truncate">
                  {eventStepLabel(event)}
                </span>
                {event.message && (
                  <span className="text-muted-foreground truncate hidden sm:inline">
                    {event.message}
                  </span>
                )}
              </div>
            ))}
          </div>
        </GlassCard>
      )}
    </div>
  )
}

/* ── page ── */

export function PipelinePage() {
  const [activeTab, setActiveTab] = useState('runs')
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null)

  const {
    data: assetsData,
    isLoading: assetsLoading,
    error: assetsError,
  } = usePipelineAssets()

  const {
    data: runsData,
    isLoading: runsLoading,
    error: runsError,
    refetch: refetchRuns,
  } = usePipelineRuns()

  const {
    events,
    status: eventsStatus,
    error: eventsError,
  } = useRunEvents(selectedRunId)

  const selectedRun = useMemo(
    () => runsData?.runs?.find((r) => r.run_id === selectedRunId) ?? undefined,
    [runsData, selectedRunId],
  )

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

  return (
    <PageShell
      className="h-screen"
      navbarProps={{ position: 'static' }}
      mainClassName="overflow-hidden"
    >
      <div className="flex flex-col flex-1 px-12 py-10 gap-6 overflow-auto">
        {/* Header */}
        <div className="flex items-center justify-between gap-4">
          <div className="flex flex-col gap-1">
            <h1 className="m-0 font-mono text-2xl font-bold text-foreground">
              流水线
            </h1>
            <p className="m-0 text-sm text-muted-foreground">
              Dagster pipeline monitor for asset lineage, run history, and live execution progress
            </p>
          </div>
          <button
            onClick={() => refetchRuns()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm text-muted-foreground hover:text-foreground transition-colors"
          >
            <RefreshCw size={14} />
            Refresh
          </button>
        </div>

        {/* Tabs */}
        <Tabs value={activeTab} onValueChange={handleTabChange}>
          <div className="flex items-center gap-4">
            <TabsList>
              <TabsTrigger value="assets">资产谱系</TabsTrigger>
              <TabsTrigger value="runs">
                运行列表
                {runsData?.runs?.length ? (
                  <span className="ml-1.5 inline-flex items-center justify-center w-5 h-5 rounded-full bg-[hsl(var(--accent)/0.15)] text-[10px] font-medium text-accent">
                    {runsData.runs.length}
                  </span>
                ) : null}
              </TabsTrigger>
              <TabsTrigger value="detail">
                运行详情
                {selectedRunId && (
                  <span className="ml-1.5 inline-flex items-center justify-center w-5 h-5 rounded-full bg-[hsl(var(--color-status-draft)/0.15)] text-[10px] font-medium text-[hsl(var(--color-status-draft))]">
                    <Play size={10} className="fill-current" />
                  </span>
                )}
              </TabsTrigger>
            </TabsList>
          </div>

          <TabsContent value="assets">
            <AssetLineageView
              nodes={assetsData?.nodes}
              isLoading={assetsLoading}
              error={assetsError}
            />
          </TabsContent>

          <TabsContent value="runs">
            <RunsTableView
              runs={runsData?.runs}
              isLoading={runsLoading}
              error={runsError}
              selectedRunId={selectedRunId}
              onSelectRun={handleSelectRun}
            />
          </TabsContent>

          <TabsContent value="detail">
            <RunDetailView
              runId={selectedRunId}
              events={events}
              eventsStatus={eventsStatus}
              eventsError={eventsError}
              run={selectedRun}
            />
          </TabsContent>
        </Tabs>
      </div>
    </PageShell>
  )
}
