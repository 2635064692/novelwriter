import { useEffect, useState, useMemo, type KeyboardEvent } from 'react'
import { cn } from '@/lib/utils'
import { Input } from '@/components/ui/input'
import { useWorldGraphCatalog } from '@/hooks/world/useWorldGraph'
import { LABELS } from '@/constants/labels'
import { useUiLocale } from '@/contexts/UiLocaleContext'
import type { GraphEntity } from '@/types/api'

export function EntityNavigator({ novelId, selectedEntityId, onSelectEntity, bottomSlot }: {
  novelId: number
  selectedEntityId: string | null
  onSelectEntity: (id: string) => void
  bottomSlot?: React.ReactNode
}) {
  const { locale, t } = useUiLocale()
  const [search, setSearch] = useState('')
  const [typeFilter, setTypeFilter] = useState<Set<string>>(new Set())
  const { data: entities = [], isLoading } = useWorldGraphCatalog(novelId)

  const entityTypes = useMemo(
    () => [...new Set(entities.map(e => e.entity_type))],
    [entities],
  )

  const filtered = useMemo(() => {
    const q = search.toLowerCase()
    const list = entities.filter(e => {
      if (typeFilter.size > 0 && !typeFilter.has(e.entity_type)) return false
      if (!q) return true
      return e.name.toLowerCase().includes(q) || e.aliases.some(a => a.toLowerCase().includes(q))
    })
    return list.sort((a, b) => a.name.localeCompare(b.name))
  }, [entities, search, typeFilter])

  useEffect(() => {
    if (selectedEntityId === null) return
    const el = document.getElementById(`entity-${selectedEntityId}`)
    el?.scrollIntoView({ block: 'nearest' })
  }, [selectedEntityId, entities])

  const toggleType = (type: string) => {
    setTypeFilter(prev => {
      const next = new Set(prev)
      if (next.has(type)) next.delete(type); else next.add(type)
      return next
    })
  }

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
        {entityTypes.length > 0 && (
          <div className="flex flex-wrap gap-1">
            {entityTypes.map(type => (
              <button
                key={type}
                type="button"
                onClick={() => toggleType(type)}
                className={cn(
                  'rounded-full px-2 py-0.5 text-xs border transition-colors',
                  typeFilter.has(type)
                    ? 'bg-[var(--nw-glass-bg-hover)] text-foreground border-[var(--nw-glass-border-hover)]'
                    : 'border-[var(--nw-glass-border)] text-muted-foreground hover:bg-[var(--nw-glass-bg-hover)]',
                )}
              >
                {type}
              </button>
            ))}
          </div>
        )}
      </div>
      <div className="nw-scrollbar-thin min-h-0 flex-1 overflow-y-auto">
        {isLoading ? (
          <div className="space-y-1 p-2">
            {Array.from({ length: 5 }, (_, i) => (
              <div key={i} className="h-9 rounded bg-muted animate-pulse" />
            ))}
          </div>
        ) : filtered.map(e => (
          <EntityRow
            key={e.id}
            entity={e}
            locale={locale}
            selected={e.id === selectedEntityId}
            onClick={() => onSelectEntity(e.id)}
          />
        ))}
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
