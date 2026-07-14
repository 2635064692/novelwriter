import { cn } from '@/lib/utils'
import { LABELS } from '@/constants/labels'
import { useUiLocale } from '@/contexts/UiLocaleContext'
import { useNovelCopilot } from '@/components/novel-copilot/NovelCopilotContext'
import { buildRelationshipResearchCopilotLaunchArgs } from '@/components/novel-copilot/novelCopilotLauncher'
import { Sparkles } from 'lucide-react'

/** Atlas Path U: no SQL relationship list; counts come from graph seed/edges in main pane. */
export function RelationshipSidebarPanel({
  selectedEntityId,
  selectedEntityName,
  className,
}: {
  novelId: number
  selectedEntityId: string | null
  selectedEntityName?: string | null
  onRequestNewRelationship?: () => void
  onOpenDraftReview?: () => void
  className?: string
}) {
  const { t } = useUiLocale()
  const copilot = useNovelCopilot()

  return (
    <div
      className={cn('flex items-center gap-2 px-3 py-2', className)}
      data-testid="relationship-sidebar-panel"
    >
      <span className="text-xs font-medium text-foreground">{t('worldModel.relationship.sidebarTitle')}</span>
      <span className="text-xs text-muted-foreground/70">graph</span>
      <div className="ml-auto flex items-center gap-1">
        <button
          type="button"
          className="h-7 w-7 inline-flex items-center justify-center rounded-md text-muted-foreground hover:text-foreground hover:bg-[var(--nw-glass-bg-hover)] transition-colors"
          onClick={() => copilot.openDrawer(...buildRelationshipResearchCopilotLaunchArgs({
            entityId: null,
            entityName: selectedEntityName,
            surface: 'atlas',
          }))}
          title={t('worldModel.relationship.aiSuggestions')}
          disabled={selectedEntityId === null}
        >
          <Sparkles className="h-3.5 w-3.5" />
        </button>
        <span className="sr-only">{LABELS.REL_NEW}</span>
      </div>
    </div>
  )
}
