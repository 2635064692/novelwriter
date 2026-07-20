import { useMemo } from 'react'
import { cn } from '@/lib/utils'
import { getSystemDisplayTypeLabel } from '@/lib/worldSystemDisplay'
import { Input } from '@/components/ui/input'
import { useWorldSystems } from '@/hooks/world/useSystems'
import { useUiLocale } from '@/contexts/UiLocaleContext'
import type { DraftReviewKind } from '@/components/atlas/review/DraftReviewSummaryCard'
import { useNovelCopilot } from '@/components/novel-copilot/NovelCopilotContext'
import { buildDraftCleanupCopilotLaunchArgs } from '@/components/novel-copilot/novelCopilotLauncher'
import { Sparkles } from 'lucide-react'

/** Path U: entity/relationship SQL drafts are not listed; systems drafts only. */
export function DraftReviewNavigator({
  novelId,
  kind,
  onKindChange,
  search,
  onSearchChange,
  activeItemId,
  onSelectItem,
  className,
}: {
  novelId: number
  kind: DraftReviewKind
  onKindChange: (k: DraftReviewKind) => void
  search: string
  onSearchChange: (v: string) => void
  activeItemId: number | null
  onSelectItem: (kind: DraftReviewKind, id: number) => void
  className?: string
}) {
  const { t } = useUiLocale()
  const copilot = useNovelCopilot()
  const { data: draftSystems = [] } = useWorldSystems(novelId, { status: 'draft' })
  const q = search.trim().toLowerCase()

  const listItems = useMemo(() => {
    if (kind !== 'systems') return [] as Array<{ id: number; title: string; subtitle?: string }>
    return draftSystems
      .filter((s) => {
        if (!q) return true
        const hay = `${s.name ?? ''} ${s.description ?? ''} ${s.display_type}`.toLowerCase()
        return hay.includes(q)
      })
      .map((s) => ({
        id: s.id,
        title: s.name || `System #${s.id}`,
        subtitle: getSystemDisplayTypeLabel(s.display_type),
      }))
  }, [kind, draftSystems, q])

  const kinds: DraftReviewKind[] = ['systems']

  return (
    <div
      className={cn(
        'shrink-0 flex flex-col min-h-0 h-full w-[280px] overflow-hidden border-r border-[var(--nw-glass-border)] bg-[var(--nw-glass-bg)] backdrop-blur-2xl',
        className,
      )}
      data-testid="draft-review-navigator"
    >
      <div className="shrink-0 p-4 space-y-2">
        <div className="flex items-center gap-1">
          {kinds.map((k) => (
            <button
              key={k}
              type="button"
              className={cn(
                'rounded-full px-2 py-0.5 text-xs border transition-colors',
                kind === k
                  ? 'bg-[var(--nw-glass-bg-hover)] text-foreground border-[var(--nw-glass-border-hover)]'
                  : 'border-[var(--nw-glass-border)] text-muted-foreground hover:bg-[var(--nw-glass-bg-hover)]',
              )}
              onClick={() => onKindChange(k)}
            >
              {k === 'systems' ? t('worldModel.common.systems') : k}
            </button>
          ))}
          <button
            type="button"
            className="ml-auto h-7 w-7 inline-flex items-center justify-center rounded-md text-muted-foreground hover:text-foreground hover:bg-[var(--nw-glass-bg-hover)]"
            onClick={() => copilot.openDrawer(...buildDraftCleanupCopilotLaunchArgs({ surface: 'atlas' }))}
            title={t('worldModel.common.draftReview')}
          >
            <Sparkles className="h-3.5 w-3.5" />
          </button>
        </div>
        <Input
          placeholder={t('worldModel.common.searchEntities')}
          value={search}
          onChange={(e) => onSearchChange(e.target.value)}
          className="h-9 text-sm bg-transparent border-[var(--nw-glass-border)]"
        />
        <div className="text-[11px] text-muted-foreground">
          Path U: entity/relationship drafts via SQL GET disabled
        </div>
      </div>
      <div className="nw-scrollbar-thin min-h-0 flex-1 overflow-y-auto">
        {listItems.map((item) => (
          <button
            key={item.id}
            type="button"
            className={cn(
              'w-full text-left px-4 py-2 text-sm transition-colors',
              activeItemId === item.id
                ? 'bg-[var(--nw-glass-bg-hover)] border-l-2 border-l-accent'
                : 'hover:bg-[var(--nw-glass-bg-hover)]',
            )}
            onClick={() => onSelectItem(kind, item.id)}
          >
            <div className="truncate text-foreground">{item.title}</div>
            {item.subtitle ? (
              <div className="text-xs text-muted-foreground truncate">{item.subtitle}</div>
            ) : null}
          </button>
        ))}
        {listItems.length === 0 ? (
          <div className="px-4 py-6 text-xs text-muted-foreground">
            {t('worldModel.entity.empty')}
          </div>
        ) : null}
      </div>
    </div>
  )
}
