import { useEffect, useState } from 'react'
import { Loader2, X, AlertCircle } from 'lucide-react'
import { SurfaceCard } from './SurfaceCard'
import { usePipelineOutput } from '@/hooks/pipeline/usePipelineOutput'
import { ApiError } from '@/services/apiClient'
import { cn } from '@/lib/utils'

export function OutputDrawer({
  open,
  onClose,
  assetKey,
  outputId,
  novelId,
  chapterNumber,
  status,
  error,
}: {
  open: boolean
  onClose: () => void
  assetKey: string | null
  outputId: number | null
  novelId?: number | null
  chapterNumber?: number | null
  status?: string | null
  error?: string | null
}) {
  const [wantFull, setWantFull] = useState(false)

  useEffect(() => {
    if (!open) setWantFull(false)
  }, [open, outputId, assetKey, novelId, chapterNumber])

  const canFetch =
    open && (outputId != null || (novelId != null && chapterNumber != null && assetKey))
  const { data, isLoading, isError, error: fetchError, refetch, isFetching } = usePipelineOutput({
    outputId,
    novelId,
    chapterNumber,
    assetKey,
    full: wantFull,
    enabled: Boolean(canFetch && (outputId != null || assetKey)),
  })

  if (!open) return null

  const label = assetKey?.split('/').pop() || assetKey || '节点'
  const isNotFound = fetchError instanceof ApiError && fetchError.status === 404
  const showHardError = canFetch && isError && !isNotFound
  const showEmpty =
    canFetch &&
    !isLoading &&
    ((!isError && !data) || isNotFound)

  return (
    <div className="fixed inset-y-0 right-0 z-40 flex w-full max-w-md flex-col border-l border-[hsl(var(--nw-border-subtle))] bg-[hsl(var(--background))] shadow-xl">
      <div className="flex items-start justify-between gap-3 border-b border-[hsl(var(--nw-border-subtle))] px-4 py-3">
        <div className="min-w-0">
          <div className="text-xs text-[hsl(var(--nw-text-secondary))]">节点产物</div>
          <div className="truncate font-mono text-sm font-medium text-[hsl(var(--nw-text-primary))]">
            {label}
          </div>
          {status && (
            <div className="mt-0.5 text-xs text-[hsl(var(--nw-text-secondary))]">状态 · {status}</div>
          )}
        </div>
        <button
          type="button"
          onClick={onClose}
          className="rounded p-1 text-[hsl(var(--nw-text-secondary))] hover:bg-[hsl(var(--nw-surface-hover))] hover:text-[hsl(var(--nw-text-primary))]"
          aria-label="关闭"
        >
          <X size={16} />
        </button>
      </div>

      <div className="flex-1 overflow-auto p-4">
        {error && (
          <div className="mb-3 text-xs text-[hsl(var(--nw-accent-red))]">{error}</div>
        )}

        {!outputId && !assetKey && (
          <EmptyState message="未选择节点" />
        )}

        {canFetch && isLoading && (
          <div className="flex items-center gap-2 text-sm text-[hsl(var(--nw-text-secondary))]">
            <Loader2 size={14} className="animate-spin" />
            加载产物…
          </div>
        )}

        {showHardError && (
          <SurfaceCard className="flex flex-col gap-2 p-4">
            <div className="flex items-center gap-2 text-sm text-[hsl(var(--nw-accent-red))]">
              <AlertCircle size={14} />
              {fetchError instanceof Error ? fetchError.message : '加载失败'}
            </div>
            <button
              type="button"
              onClick={() => void refetch()}
              className="self-start text-xs text-[hsl(var(--accent))]"
            >
              重试
            </button>
          </SurfaceCard>
        )}

        {showEmpty && (
          <EmptyState message="无持久化产物" hint="该节点未写入 PipelineAssetOutput。" />
        )}

        {data && (
          <div className="flex flex-col gap-3">
            {data.truncated && (
              <div
                className={cn(
                  'rounded-[var(--nw-radius-btn)] border border-[hsl(var(--nw-accent-amber)/0.4)]',
                  'bg-[hsl(var(--nw-accent-amber)/0.1)] px-3 py-2 text-xs text-[hsl(var(--nw-accent-amber))]',
                )}
              >
                预览已截断
                {data.total_bytes != null ? ` · 约 ${data.total_bytes} bytes` : ''}
                {!wantFull && (
                  <button
                    type="button"
                    className="ml-2 underline"
                    onClick={() => setWantFull(true)}
                    disabled={isFetching}
                  >
                    请求完整
                  </button>
                )}
                {wantFull && isFetching && (
                  <span className="ml-2 inline-flex items-center gap-1">
                    <Loader2 size={12} className="animate-spin" />
                    加载完整…
                  </span>
                )}
              </div>
            )}
            <dl className="grid grid-cols-2 gap-2 text-xs">
              <div>
                <dt className="text-[hsl(var(--nw-text-secondary))]">Serializer</dt>
                <dd className="font-mono">{data.serializer || '-'}</dd>
              </div>
              <div>
                <dt className="text-[hsl(var(--nw-text-secondary))]">Schema</dt>
                <dd className="font-mono">{data.schema_version || '-'}</dd>
              </div>
              <div className="col-span-2">
                <dt className="text-[hsl(var(--nw-text-secondary))]">Hash</dt>
                <dd className="truncate font-mono" title={data.payload_hash || undefined}>
                  {data.payload_hash || '-'}
                </dd>
              </div>
            </dl>
            <pre className="max-h-[60vh] overflow-auto rounded-[var(--nw-radius-btn)] bg-[hsl(var(--nw-surface-hover))] p-3 text-[11px] leading-relaxed text-[hsl(var(--nw-text-primary))]">
              {formatPayload(data.payload)}
            </pre>
          </div>
        )}
      </div>
    </div>
  )
}

function EmptyState({ message, hint }: { message: string; hint?: string }) {
  return (
    <SurfaceCard className="flex flex-col items-center gap-2 px-4 py-10 text-center">
      <div className="text-sm font-medium text-[hsl(var(--nw-text-primary))]">{message}</div>
      {hint && <div className="text-xs text-[hsl(var(--nw-text-secondary))]">{hint}</div>}
    </SurfaceCard>
  )
}

function formatPayload(payload: unknown): string {
  if (payload == null) return 'null'
  if (typeof payload === 'string') {
    try {
      return JSON.stringify(JSON.parse(payload), null, 2)
    } catch {
      return payload
    }
  }
  try {
    return JSON.stringify(payload, null, 2)
  } catch {
    return String(payload)
  }
}
