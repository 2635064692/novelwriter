import { SurfaceCard } from './SurfaceCard'
import { cn } from '@/lib/utils'
import type { PipelineEvent } from '@/types/pipeline'

function stepBorderClass(type: string): string {
  const s = type.toLowerCase()
  if (s === 'step_success' || s === 'asset_materialization') {
    return 'border-l-[hsl(var(--nw-accent-green))]'
  }
  if (s === 'step_failure') return 'border-l-[hsl(var(--nw-accent-red))]'
  if (s === 'step_start') return 'border-l-[hsl(var(--accent))]'
  return 'border-l-[hsl(var(--nw-accent-amber))]'
}

function statusBadgeClass(status: string): string {
  const s = status.toLowerCase()
  if (s === 'success' || s === 'completed') {
    return 'bg-[hsl(var(--nw-accent-green)/0.15)] text-[hsl(var(--nw-accent-green))]'
  }
  if (s === 'running' || s === 'started' || s === 'starting') {
    return 'bg-[hsl(var(--accent)/0.15)] text-[hsl(var(--accent))]'
  }
  if (s === 'failure' || s === 'failed' || s === 'error') {
    return 'bg-[hsl(var(--nw-accent-red)/0.15)] text-[hsl(var(--nw-accent-red))]'
  }
  return 'bg-[hsl(var(--nw-accent-amber)/0.15)] text-[hsl(var(--nw-accent-amber))]'
}

function formatTimestamp(ts: number | null): string {
  if (!ts) return '-'
  return new Date(ts * 1000).toLocaleString()
}

function eventStepLabel(event: PipelineEvent): string {
  return event.step_key || event.asset_key || event.type.toLowerCase().replace(/_/g, ' ')
}

export function EventsPanel({
  events,
  debug,
  onDebugChange,
  rawCount,
}: {
  events: PipelineEvent[]
  debug: boolean
  onDebugChange: (v: boolean) => void
  rawCount?: number
}) {
  return (
    <SurfaceCard className="p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <h3 className="text-sm font-medium text-[hsl(var(--nw-text-primary))]">
          Events ({events.length}
          {rawCount != null && rawCount !== events.length ? ` / ${rawCount}` : ''})
        </h3>
        <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-[hsl(var(--nw-text-secondary))]">
          <input
            type="checkbox"
            checked={debug}
            onChange={(e) => onDebugChange(e.target.checked)}
            className="h-3.5 w-3.5 rounded border-[hsl(var(--nw-border-subtle))]"
          />
          显示 debug
        </label>
      </div>
      {events.length === 0 ? (
        <div className="text-xs text-[hsl(var(--nw-text-secondary))]">
          {debug ? '暂无事件' : '无精简事件（可开启 debug 查看全量）'}
        </div>
      ) : (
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
      )}
    </SurfaceCard>
  )
}
