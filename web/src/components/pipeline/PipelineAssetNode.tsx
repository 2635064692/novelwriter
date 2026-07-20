import { memo } from 'react'
import { Handle, Position, type Node, type NodeProps } from '@xyflow/react'
import { cn } from '@/lib/utils'
import type { PipelineAssetNodeData } from '@/lib/pipeline/buildGraphFromCheckpoints'

function statusDot(status: string): string {
  const s = status.toLowerCase()
  if (s === 'success' || s === 'completed') return 'bg-[hsl(var(--nw-accent-green))]'
  if (s === 'running' || s === 'started' || s === 'starting' || s === 'queued') {
    return 'bg-[hsl(var(--accent))]'
  }
  if (s === 'failure' || s === 'failed' || s === 'error') return 'bg-[hsl(var(--nw-accent-red))]'
  if (s === 'stale') return 'bg-[hsl(var(--nw-accent-amber))]'
  return 'bg-[hsl(var(--nw-text-tertiary))]'
}

function statusBadge(status: string): string {
  const s = status.toLowerCase()
  if (s === 'success' || s === 'completed') {
    return 'bg-[hsl(var(--nw-accent-green)/0.15)] text-[hsl(var(--nw-accent-green))]'
  }
  if (s === 'running' || s === 'started' || s === 'starting' || s === 'queued') {
    return 'bg-[hsl(var(--accent)/0.15)] text-[hsl(var(--accent))]'
  }
  if (s === 'failure' || s === 'failed' || s === 'error') {
    return 'bg-[hsl(var(--nw-accent-red)/0.15)] text-[hsl(var(--nw-accent-red))]'
  }
  if (s === 'stale') {
    return 'bg-[hsl(var(--nw-accent-amber)/0.15)] text-[hsl(var(--nw-accent-amber))]'
  }
  return 'bg-[hsl(var(--nw-surface-hover))] text-[hsl(var(--nw-text-secondary))]'
}

function statusLabel(status: string): string {
  const s = status.toLowerCase()
  if (s === 'success' || s === 'completed') return '成功'
  if (s === 'running' || s === 'started' || s === 'starting') return '运行中'
  if (s === 'failure' || s === 'failed' || s === 'error') return '失败'
  if (s === 'queued') return '排队中'
  if (s === 'stale') return '已失效'
  if (s === 'skipped') return '已跳过'
  if (s === 'missing') return '缺失'
  if (s === 'deleted') return '已删除'
  return status || '未完成'
}

function PipelineAssetNodeInner({ data }: NodeProps<Node<PipelineAssetNodeData>>) {
  return (
    <div
      className={cn(
        'min-w-[180px] max-w-[200px] rounded-[var(--nw-radius-btn)] border bg-[hsl(var(--nw-surface))] px-3 py-2 shadow-sm transition-shadow',
        data.isSelected
          ? 'border-[hsl(var(--accent))] ring-2 ring-[hsl(var(--accent)/0.35)]'
          : 'border-[hsl(var(--nw-border-subtle))]',
      )}
    >
      <Handle
        type="target"
        position={Position.Left}
        className="!h-2 !w-2 !border-0 !bg-[hsl(var(--nw-border-subtle))]"
      />
      <div className="flex items-center gap-1.5">
        <span className={cn('h-2 w-2 shrink-0 rounded-full', statusDot(data.status))} />
        <span className="truncate font-mono text-xs font-medium text-[hsl(var(--nw-text-primary))]">
          {data.label}
        </span>
      </div>
      <div className="mt-1.5 flex items-center gap-1.5">
        <span
          className={cn(
            'inline-flex rounded-full px-1.5 py-0.5 text-[10px] font-medium',
            statusBadge(data.status),
          )}
        >
          {statusLabel(data.status)}
        </span>
        {data.outputId != null && (
          <span className="text-[10px] text-[hsl(var(--nw-text-secondary))]">产物</span>
        )}
      </div>
      {data.error && (
        <div className="mt-1 line-clamp-2 text-[10px] text-[hsl(var(--nw-accent-red))]">
          {data.error}
        </div>
      )}
      <Handle
        type="source"
        position={Position.Right}
        className="!h-2 !w-2 !border-0 !bg-[hsl(var(--nw-border-subtle))]"
      />
    </div>
  )
}

export const PipelineAssetNode = memo(PipelineAssetNodeInner)
