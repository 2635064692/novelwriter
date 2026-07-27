import { useEffect, useState, useRef, useCallback, type KeyboardEvent, type UIEvent } from 'react'
import { cn } from '@/lib/utils'
import { Input } from '@/components/ui/input'
import { useWorldGraphCatalog } from '@/hooks/world/useWorldGraph'
import { LABELS } from '@/constants/labels'
import { useUiLocale } from '@/contexts/UiLocaleContext'
import type { GraphEntity } from '@/types/api'

/** Align with backend KNOWN_ENTITY_TYPES (+ Other). */
const CATALOG_ENTITY_TYPES = [
  'Character',
  'Event',
  'Faction',
  'Skill',
  'Item',
  'Location',
  'Concept',
  'Other',
] as const

const SEARCH_DEBOUNCE_MS = 300
const SCROLL_END_THRESHOLD_PX = 80

export function EntityNavigator({ novelId, selectedEntityId, onSelectEntity, bottomSlot }: {
  novelId: number
  selectedEntityId: string | null
  onSelectEntity: (id: string) => void
  bottomSlot?: React.ReactNode
}) {
  const { locale, t } = useUiLocale()
  const [search, setSearch] = useState('')
  const [debouncedQ, setDebouncedQ] = useState('')
  const [entityType, setEntityType] = useState<string | null>(null)

  useEffect(() => {
    const handle = window.setTimeout(() => setDebouncedQ(search.trim()), SEARCH_DEBOUNCE_MS)
    return () => window.clearTimeout(handle)
  }, [search])

  const {
    items: entities,
    isLoading,
    isError,
    isFetchingNextPage,
    hasNextPage,
    fetchNextPage,
    refetch,
    isFetchNextPageError,
  } = useWorldGraphCatalog(novelId, {
    q: debouncedQ || null,
    entityType,
  })

  const fetchingRef = useRef(false)

  useEffect(() => {
    if (!isFetchingNextPage) fetchingRef.current = false
  }, [isFetchingNextPage])

  const tryFetchNext = useCallback(() => {
    if (!hasNextPage || isFetchingNextPage || fetchingRef.current) return
    fetchingRef.current = true
    void fetchNextPage()
  }, [hasNextPage, isFetchingNextPage, fetchNextPage])

  const onListScroll = useCallback((e: UIEvent<HTMLDivElement>) => {
    const el = e.currentTarget
    if (el.scrollHeight - el.scrollTop - el.clientHeight <= SCROLL_END_THRESHOLD_PX) {
      tryFetchNext()
    }
  }, [tryFetchNext])

  useEffect(() => {
    if (selectedEntityId === null) return
    const el = document.getElementById(`entity-${selectedEntityId}`)
    el?.scrollIntoView({ block: 'nearest' })
  }, [selectedEntityId, entities])

  const hasFilter = Boolean(debouncedQ) || Boolean(entityType)
  const showInitialLoading = isLoading && entities.length === 0
  const showInitialError = isError && entities.length === 0 && !isLoading
  const showEmpty = !isLoading && !isError && entities.length === 0

  return (
    <div
      className="shrink-0 flex flex-col min-h-0 h-full w-[280px] overflow-hidden border-r border-[var(--nw-glass-border)] bg-[var(--nw-glass-bg)] backdrop-blur-2xl"
      data-testid="entity-navigator"
    >
      <div className="shrink-0 p-4 space-y-2">
        <Input
          placeholder={t('worldModel.common.searchEntities')}
          value={search}
          onChange={e => setSearch(e.target.value)}
          className="h-9 text-sm bg-transparent border-[var(--nw-glass-border)] placeholder:text-muted-foreground/70 focus-visible:ring-accent focus-visible:ring-offset-0"
          data-testid="entity-search"
        />
        <div className="flex flex-wrap gap-1">
          <button
            type="button"
            onClick={() => setEntityType(null)}
            className={cn(
              'rounded-full px-2 py-0.5 text-xs border transition-colors',
              entityType === null
                ? 'bg-[var(--nw-glass-bg-hover)] text-foreground border-[var(--nw-glass-border-hover)]'
                : 'border-[var(--nw-glass-border)] text-muted-foreground hover:bg-[var(--nw-glass-bg-hover)]',
            )}
            data-testid="entity-type-all"
          >
            {t('worldModel.common.all')}
          </button>
          {CATALOG_ENTITY_TYPES.map(type => (
            <button
              key={type}
              type="button"
              onClick={() => setEntityType(prev => (prev === type ? null : type))}
              className={cn(
                'rounded-full px-2 py-0.5 text-xs border transition-colors',
                entityType === type
                  ? 'bg-[var(--nw-glass-bg-hover)] text-foreground border-[var(--nw-glass-border-hover)]'
                  : 'border-[var(--nw-glass-border)] text-muted-foreground hover:bg-[var(--nw-glass-bg-hover)]',
              )}
              data-testid={`entity-type-${type}`}
            >
              {LABELS.ENTITY_TYPE_LABEL(type, locale)}
            </button>
          ))}
        </div>
      </div>
      <div
        className="nw-scrollbar-thin min-h-0 flex-1 overflow-y-auto"
        onScroll={onListScroll}
        data-testid="entity-list"
      >
        {showInitialLoading ? (
          <div className="space-y-1 p-2" data-testid="entity-list-loading">
            {Array.from({ length: 5 }, (_, i) => (
              <div key={i} className="h-9 rounded bg-muted animate-pulse" />
            ))}
          </div>
        ) : showInitialError ? (
          <div className="p-4 text-sm text-muted-foreground space-y-2" data-testid="entity-list-error">
            <p>{t('worldModel.common.loadFailed')}</p>
            <button
              type="button"
              className="text-accent underline text-xs"
              onClick={() => void refetch()}
              data-testid="entity-list-retry"
            >
              {t('worldModel.common.retry')}
            </button>
          </div>
        ) : showEmpty ? (
          <div className="p-4 text-sm text-muted-foreground space-y-2" data-testid="entity-list-empty">
            <p>{hasFilter ? t('worldModel.common.noMatchingEntities') : t('worldModel.common.noEntities')}</p>
            {hasFilter ? (
              <button
                type="button"
                className="text-accent underline text-xs"
                onClick={() => {
                  setSearch('')
                  setDebouncedQ('')
                  setEntityType(null)
                }}
                data-testid="entity-clear-filters"
              >
                {t('worldModel.common.clearFilters')}
              </button>
            ) : null}
          </div>
        ) : (
          <>
            {entities.map(e => (
              <EntityRow
                key={e.id}
                entity={e}
                locale={locale}
                selected={e.id === selectedEntityId}
                onClick={() => onSelectEntity(e.id)}
              />
            ))}
            <div className="px-4 py-2 text-xs text-muted-foreground text-center" data-testid="entity-list-footer">
              {isFetchingNextPage ? (
                <span data-testid="entity-list-loading-more">{t('worldModel.common.loadingMore')}</span>
              ) : isFetchNextPageError ? (
                <button
                  type="button"
                  className="text-accent underline"
                  onClick={() => void fetchNextPage()}
                  data-testid="entity-list-load-more-retry"
                >
                  {t('worldModel.common.loadMoreFailed')} · {t('worldModel.common.retry')}
                </button>
              ) : hasNextPage ? null : entities.length > 0 ? (
                <span data-testid="entity-list-end">{t('worldModel.common.loadAllDone')}</span>
              ) : null}
            </div>
          </>
        )}
      </div>
      <div className="shrink-0 p-3 border-t border-[var(--nw-glass-border)] space-y-2">
        {bottomSlot ? <div className="space-y-2">{bottomSlot}</div> : null}
      </div>
    </div>
  )
}

function EntityRow({ entity, locale, selected, onClick }: {
  entity: GraphEntity
  locale: 'zh' | 'en'
  selected: boolean
  onClick: () => void
}) {
  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      onClick()
    }
  }

  return (
    <div
      id={`entity-${entity.id}`}
      className={cn(
        'group w-full scroll-mb-64 text-left px-4 py-2 text-sm flex items-center gap-2 transition-colors cursor-pointer',
        selected ? 'bg-[var(--nw-glass-bg-hover)] border-l-2 border-l-accent' : 'hover:bg-[var(--nw-glass-bg-hover)]',
      )}
      role="button"
      tabIndex={0}
      onClick={onClick}
      onKeyDown={handleKeyDown}
      data-testid={`entity-row-${entity.id}`}
    >
      <span className="truncate flex-1 text-foreground">{entity.name}</span>
      <span className="text-xs text-muted-foreground shrink-0">{LABELS.ENTITY_TYPE_LABEL(entity.entity_type, locale)}</span>
    </div>
  )
}
