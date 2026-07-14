import { useMemo, useState } from 'react'
import { DndContext, closestCenter, type DragEndEvent } from '@dnd-kit/core'
import { SortableContext, verticalListSortingStrategy, useSortable } from '@dnd-kit/sortable'
import { CSS } from '@dnd-kit/utilities'
import { cn } from '@/lib/utils'
import { InlineEdit } from '@/components/world-model/shared/InlineEdit'
import { AttributeRow } from '@/components/world-model/entities/AttributeRow'
import { ConfirmDialog } from '@/components/ui/confirm-dialog'
import { GlassSurface } from '@/components/ui/glass-surface'
import { useWorldEntity, useUpdateEntity, useDeleteEntity, useCreateAttribute, useReorderAttributes } from '@/hooks/world/useEntities'
import { useWorldGraphEntity } from '@/hooks/world/useWorldGraph'
import type { GraphEntity, WorldEntityAttribute } from '@/types/api'
import type { CopilotContextStage } from '@/types/copilot'
import { useNovelCopilot } from '@/components/novel-copilot/NovelCopilotContext'
import { buildCurrentEntityCopilotLaunchArgs } from '@/components/novel-copilot/novelCopilotLauncher'
import { useUiLocale } from '@/contexts/UiLocaleContext'
import { Sparkles } from 'lucide-react'

function SortableAttributeRow({ novelId, entityId, attribute }: {
  novelId: number
  entityId: number
  attribute: WorldEntityAttribute
}) {
  const { attributes, listeners, setNodeRef, transform, transition } = useSortable({ id: attribute.id })
  return (
    <div ref={setNodeRef} style={{ transform: CSS.Transform.toString(transform), transition }} {...attributes}>
      <AttributeRow novelId={novelId} entityId={entityId} attribute={attribute} dragListeners={listeners} />
    </div>
  )
}

const COMMON_TYPES = ['Character', 'Location', 'Faction', 'Concept', 'Vehicle', 'Item']

function graphReadonlyAttributes(entity: GraphEntity): WorldEntityAttribute[] {
  const now = entity.updated_at || entity.created_at || ''
  const rows: Array<{ key: string; surface: string }> = [
    { key: 'id', surface: entity.id },
    { key: 'entity_type', surface: entity.entity_type },
    { key: 'status', surface: entity.status },
    { key: 'origin', surface: entity.origin },
  ]
  if (entity.description) rows.push({ key: 'description', surface: entity.description })
  ;(entity.aliases ?? []).forEach((alias, i) => {
    rows.push({ key: `alias_${i + 1}`, surface: alias })
  })
  return rows.map((row, index) => ({
    id: -(index + 1),
    entity_id: 0,
    key: row.key,
    surface: row.surface,
    truth: null,
    visibility: 'active' as const,
    origin: entity.origin,
    worldpack_pack_id: entity.worldpack_pack_id,
    sort_order: index,
    created_at: now,
    updated_at: now,
  }))
}

function GraphEntityDetailReadonly({ entity }: { entity: GraphEntity }) {
  const { t } = useUiLocale()
  const attributes = useMemo(() => graphReadonlyAttributes(entity), [entity])
  const aliases = entity.aliases ?? []
  const isDraft = entity.status === 'draft'
  const statusVarName = isDraft ? '--color-status-draft' : '--color-status-confirmed'
  const statusDot = {
    background: [
      'radial-gradient(circle at 30% 30%, rgba(255,255,255,0.55), rgba(255,255,255,0) 55%)',
      `radial-gradient(circle at 60% 70%, hsl(var(${statusVarName}) / 0.65), hsl(var(${statusVarName}) / 0.18) 70%)`,
    ].join(', '),
    boxShadow: `0 0 12px hsl(var(${statusVarName}) / 0.55)`,
  } as const

  return (
    <div className="flex-1 min-h-0 h-full overflow-y-auto" data-testid="entity-detail">
      <div className="max-w-5xl mx-auto px-8 py-8">
        <div className="flex items-start justify-between gap-4">
          <div className="flex-1 space-y-2">
            <div className="flex items-center gap-3">
              <span className="h-2.5 w-2.5 rounded-full" style={statusDot} aria-label={entity.status} title={entity.status} />
              <div className="text-2xl font-light text-foreground">{entity.name}</div>
            </div>
            <div className="flex items-center gap-2">
              <span className="text-xs px-2 py-0.5 rounded-full border border-[var(--nw-glass-border)] bg-[var(--nw-glass-bg)] text-muted-foreground">
                {entity.entity_type}
              </span>
              <span className={cn('text-xs', entity.status === 'confirmed' ? 'text-[hsl(var(--color-status-confirmed))]' : 'text-[hsl(var(--color-status-draft))]')}>
                {entity.status === 'confirmed' ? '✓' : '●'} {entity.status}
              </span>
            </div>
          </div>
        </div>

        <div className="mt-4">
          <div className="rounded-xl border border-[var(--nw-glass-border)] bg-[var(--nw-glass-bg)] backdrop-blur-2xl p-4">
            <div className="text-xs font-semibold tracking-wider text-muted-foreground mb-2">{t('worldModel.entity.description')}</div>
            <div className="text-sm text-foreground whitespace-pre-wrap">
              {entity.description || t('worldModel.common.description')}
            </div>
          </div>
        </div>

        <div className="mt-4">
          <div className="rounded-xl border border-[var(--nw-glass-border)] bg-[var(--nw-glass-bg)] backdrop-blur-2xl p-4">
            <div className="text-xs font-semibold tracking-wider text-muted-foreground mb-2">{t('worldModel.entity.aliases')}</div>
            <div className="flex flex-wrap items-center gap-2">
              {aliases.length === 0 ? (
                <span className="text-sm text-muted-foreground">{t('worldModel.entity.noAliases')}</span>
              ) : aliases.map((alias) => (
                <span
                  key={alias}
                  className="inline-flex items-center gap-1 rounded-full border border-[var(--nw-glass-border)] bg-[var(--nw-glass-bg)] px-2.5 py-1 text-xs text-muted-foreground"
                >
                  {alias}
                </span>
              ))}
            </div>
          </div>
        </div>

        <div className="mt-8">
          <div className="flex items-end justify-between gap-4 mb-3">
            <h3 className="text-sm font-medium text-muted-foreground">
              {t('worldModel.entity.attributes')} ({attributes.length})
            </h3>
          </div>
          <div className="rounded-xl border border-[var(--nw-glass-border)] bg-[var(--nw-glass-bg)] backdrop-blur-2xl overflow-hidden">
            <div className="grid grid-cols-[16px_120px_1fr_1fr_44px_24px] items-center px-4 py-2 text-[11px] font-semibold text-muted-foreground border-b border-[var(--nw-glass-border)]">
              <div />
              <div>{t('worldModel.entity.column.name')}</div>
              <div>{t('worldModel.entity.column.surface')}</div>
              <div>{t('worldModel.entity.column.truth')}</div>
              <div className="text-center">{t('worldModel.entity.column.visibility')}</div>
              <div />
            </div>
            {attributes.map((attr) => (
              <div
                key={attr.id}
                className="grid grid-cols-[16px_120px_1fr_1fr_44px_24px] items-center px-4 py-2.5 text-sm border-b border-[var(--nw-glass-border)] last:border-b-0"
              >
                <div />
                <div className="truncate text-muted-foreground font-mono text-xs">{attr.key}</div>
                <div className="truncate text-foreground pr-3">{attr.surface}</div>
                <div className="truncate text-muted-foreground pr-3">—</div>
                <div className="text-center text-xs text-muted-foreground">{attr.visibility}</div>
                <div />
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}

export function EntityDetail({ novelId, entityId, onDeleted, allowDelete = true, copilotSurface, copilotStage }: {
  novelId: number
  entityId: number | string | null
  onDeleted?: () => void
  allowDelete?: boolean
  copilotSurface?: 'studio' | 'atlas'
  copilotStage?: CopilotContextStage
}) {
  const { t } = useUiLocale()
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false)
  const [showTypeDropdown, setShowTypeDropdown] = useState(false)
  const [customType, setCustomType] = useState('')
  const [showMenu, setShowMenu] = useState(false)
  const [newAlias, setNewAlias] = useState('')

  const graphEntityId = typeof entityId === 'string' ? entityId : null
  const sqlEntityId = typeof entityId === 'number' ? entityId : null
  const { data: graphEntity, isLoading: graphLoading } = useWorldGraphEntity(novelId, graphEntityId)
  const { data: entity } = useWorldEntity(novelId, sqlEntityId)
  const updateEntity = useUpdateEntity(novelId)
  const deleteEntity = useDeleteEntity(novelId)
  const createAttr = useCreateAttribute(novelId, sqlEntityId ?? 0)
  const reorderAttrs = useReorderAttributes(novelId, sqlEntityId ?? 0)
  const copilot = useNovelCopilot()

  if (graphEntityId !== null) {
    if (graphLoading) {
      return (
        <div className="flex-1 flex items-center justify-center text-muted-foreground">
          {t('worldModel.entity.empty')}
        </div>
      )
    }
    if (!graphEntity) {
      return (
        <div className="flex-1 flex items-center justify-center text-muted-foreground">
          {t('worldModel.entity.empty')}
        </div>
      )
    }
    return <GraphEntityDetailReadonly entity={graphEntity} />
  }

  if (sqlEntityId == null || !entity) {
    return (
        <div className="flex-1 flex items-center justify-center text-muted-foreground">
        {t('worldModel.entity.empty')}
        </div>
      )
  }

  const resolvedEntityId = sqlEntityId

  const handleDragEnd = (event: DragEndEvent) => {
    const { active, over } = event
    if (!over || active.id === over.id) return
    const ids = entity.attributes.map(a => a.id)
    const oldIdx = ids.indexOf(active.id as number)
    const newIdx = ids.indexOf(over.id as number)
    const newOrder = [...ids]
    newOrder.splice(oldIdx, 1)
    newOrder.splice(newIdx, 0, active.id as number)
    reorderAttrs.mutate(newOrder)
  }

  const handleDelete = () => {
    deleteEntity.mutate(resolvedEntityId, { onSuccess: () => onDeleted?.() })
    setShowDeleteConfirm(false)
  }

  const handleTypeSelect = (type: string) => {
    updateEntity.mutate({ entityId: resolvedEntityId, data: { entity_type: type } })
    setShowTypeDropdown(false)
    setCustomType('')
  }

  const isDraft = entity.status === 'draft'
  const statusVarName = isDraft ? '--color-status-draft' : '--color-status-confirmed'
  const statusDot = {
    background: [
      'radial-gradient(circle at 30% 30%, rgba(255,255,255,0.55), rgba(255,255,255,0) 55%)',
      `radial-gradient(circle at 60% 70%, hsl(var(${statusVarName}) / 0.65), hsl(var(${statusVarName}) / 0.18) 70%)`,
    ].join(', '),
    boxShadow: `0 0 12px hsl(var(${statusVarName}) / 0.55)`,
  } as const

  const aliases = entity.aliases ?? []

  const handleAddAlias = () => {
    const value = newAlias.trim()
    if (!value) return
    if (aliases.some((a) => a.trim() === value)) {
      setNewAlias('')
      return
    }
    updateEntity.mutate({ entityId: resolvedEntityId, data: { aliases: [...aliases, value] } })
    setNewAlias('')
  }

  const handleRemoveAlias = (alias: string) => {
    updateEntity.mutate({ entityId: resolvedEntityId, data: { aliases: aliases.filter((a) => a !== alias) } })
  }

  return (
    <div className="flex-1 min-h-0 h-full overflow-y-auto" data-testid="entity-detail">
      <div className="max-w-5xl mx-auto px-8 py-8">
        {/* Header */}
        <div className="flex items-start justify-between gap-4">
          <div className="flex-1 space-y-2">
            <div className="flex items-center gap-3">
              <span className="h-2.5 w-2.5 rounded-full" style={statusDot} aria-label={entity.status} title={entity.status} />
              <InlineEdit
                value={entity.name}
                onSave={v => updateEntity.mutate({ entityId: resolvedEntityId, data: { name: v } })}
                className="text-2xl font-light text-foreground"
              />
            </div>
            <div className="flex items-center gap-2">
              <div className="relative">
                <button
                  className="text-xs px-2 py-0.5 rounded-full border border-[var(--nw-glass-border)] bg-[var(--nw-glass-bg)] text-muted-foreground hover:bg-[var(--nw-glass-bg-hover)] transition-colors"
                  onClick={() => setShowTypeDropdown(!showTypeDropdown)}
                >
                  {entity.entity_type}
                </button>
                {showTypeDropdown && (
                  <>
                    <div className="fixed inset-0 z-10" onClick={() => setShowTypeDropdown(false)} />
                    <GlassSurface
                      variant="floating"
                      className="absolute top-full left-0 mt-1 z-20 rounded-xl py-1 min-w-[160px]"
                    >
                      {COMMON_TYPES.map(t => (
                        <button key={t} className="block w-full text-left px-3 py-1.5 text-sm hover:bg-[var(--nw-glass-bg-hover)]" onClick={() => handleTypeSelect(t)}>
                          {t}
                        </button>
                      ))}
                      <div className="h-px bg-[var(--nw-glass-border)] mx-3 my-1" />
                      <div className="px-3 py-1">
                        <input
                          className="w-full text-sm rounded-lg border border-[var(--nw-glass-border)] bg-transparent px-2 py-1 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                          placeholder={t('worldModel.entity.customTypePlaceholder')}
                          value={customType}
                          onChange={e => setCustomType(e.target.value)}
                          onKeyDown={e => { if (e.key === 'Enter' && customType.trim()) handleTypeSelect(customType.trim()) }}
                        />
                      </div>
                    </GlassSurface>
                  </>
                )}
              </div>
              <span className={cn('text-xs', entity.status === 'confirmed' ? 'text-[hsl(var(--color-status-confirmed))]' : 'text-[hsl(var(--color-status-draft))]')}>
                {entity.status === 'confirmed' ? '✓' : '●'} {entity.status}
              </span>
              <button
                type="button"
                className="inline-flex items-center gap-1 rounded-full border border-[hsl(var(--foreground)/0.10)] bg-[hsl(var(--foreground)/0.05)] px-2 py-0.5 text-[10px] text-foreground/76 transition-colors hover:bg-[hsl(var(--foreground)/0.08)] hover:text-foreground"
                onClick={() => copilot.openDrawer(...buildCurrentEntityCopilotLaunchArgs({
                  entityId: resolvedEntityId,
                  entityName: entity.name,
                  surface: copilotSurface,
                  stage: copilotStage,
                }))}
              >
                <Sparkles className="h-3 w-3" /> {t('worldModel.entity.aiEnrich')}
              </button>
            </div>
          </div>
          {/* Menu */}
          {allowDelete ? (
            <div className="relative">
              <button className="text-muted-foreground hover:text-foreground px-2 py-1" onClick={() => setShowMenu(!showMenu)}>···</button>
              {showMenu && (
                <>
                  <div className="fixed inset-0 z-10" onClick={() => setShowMenu(false)} />
                  <GlassSurface
                    variant="floating"
                    className="absolute right-0 top-full mt-1 z-20 rounded-xl py-1 min-w-[140px]"
                  >
                    <button
                      className="block w-full text-left px-3 py-2 text-sm text-[hsl(var(--color-danger))] hover:bg-[var(--nw-glass-bg-hover)]"
                      onClick={() => { setShowMenu(false); setShowDeleteConfirm(true) }}
                      data-testid="entity-delete-menu"
                    >
                      {t('worldModel.entity.delete')}
                    </button>
                  </GlassSurface>
                </>
              )}
            </div>
          ) : null}
        </div>

        {/* Description */}
        <div className="mt-4">
          <div className="rounded-xl border border-[var(--nw-glass-border)] bg-[var(--nw-glass-bg)] backdrop-blur-2xl p-4">
            <div className="text-xs font-semibold tracking-wider text-muted-foreground mb-2">{t('worldModel.entity.description')}</div>
            <InlineEdit
              value={entity.description}
              onSave={v => updateEntity.mutate({ entityId: resolvedEntityId, data: { description: v } })}
              multiline
              variant="transparent"
              className="text-sm text-foreground"
              placeholder={t('worldModel.common.description')}
            />
          </div>
        </div>

        {/* Aliases */}
        <div className="mt-4">
          <div className="rounded-xl border border-[var(--nw-glass-border)] bg-[var(--nw-glass-bg)] backdrop-blur-2xl p-4">
            <div className="text-xs font-semibold tracking-wider text-muted-foreground mb-2">{t('worldModel.entity.aliases')}</div>
            <div className="flex flex-wrap items-center gap-2">
              {aliases.length === 0 ? (
                <span className="text-sm text-muted-foreground">{t('worldModel.entity.noAliases')}</span>
              ) : aliases.map((alias) => (
                <span
                  key={alias}
                  className="group inline-flex items-center gap-1 rounded-full border border-[var(--nw-glass-border)] bg-[var(--nw-glass-bg)] px-2.5 py-1 text-xs text-muted-foreground"
                >
                  {alias}
                  <button
                    type="button"
                    className="ml-0.5 text-muted-foreground/70 opacity-0 group-hover:opacity-100 transition-opacity hover:text-[hsl(var(--color-danger))]"
                    onClick={() => handleRemoveAlias(alias)}
                    aria-label={`Remove alias ${alias}`}
                    title={t('worldModel.common.remove')}
                  >
                    ×
                  </button>
                </span>
              ))}

              <div className="flex items-center gap-2">
                <input
                  className="h-7 w-40 rounded-full border border-[var(--nw-glass-border)] bg-transparent px-3 text-xs text-foreground placeholder:text-muted-foreground/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  value={newAlias}
                  placeholder={t('worldModel.entity.addAliasPlaceholder')}
                  onChange={(e) => setNewAlias(e.target.value)}
                  onKeyDown={(e) => { if (e.key === 'Enter') handleAddAlias() }}
                />
                <button
                  type="button"
                  className="h-7 rounded-full border border-[var(--nw-glass-border)] bg-[var(--nw-glass-bg)] px-3 text-xs text-foreground hover:bg-[var(--nw-glass-bg-hover)] transition-colors disabled:opacity-50"
                  onClick={handleAddAlias}
                  disabled={!newAlias.trim()}
                >
                  {t('worldModel.entity.addAlias')}
                </button>
              </div>
            </div>
          </div>
        </div>

        {/* Attributes */}
        <div className="mt-8">
          <div className="flex items-end justify-between gap-4 mb-3">
            <h3 className="text-sm font-medium text-muted-foreground">
              {t('worldModel.entity.attributes')} ({entity.attributes.length})
            </h3>
            <button
              type="button"
              className="text-xs rounded-full border border-[var(--nw-glass-border)] bg-[var(--nw-glass-bg)] px-3 py-1 text-foreground hover:bg-[var(--nw-glass-bg-hover)] transition-colors"
              data-testid="add-attribute"
              onClick={() => createAttr.mutate({ key: '', surface: '' })}
            >
              {t('worldModel.entity.addAttribute')}
            </button>
          </div>

          <div className="rounded-xl border border-[var(--nw-glass-border)] bg-[var(--nw-glass-bg)] backdrop-blur-2xl overflow-hidden">
            <div className="grid grid-cols-[16px_120px_1fr_1fr_44px_24px] items-center px-4 py-2 text-[11px] font-semibold text-muted-foreground border-b border-[var(--nw-glass-border)]">
              <div />
              <div>{t('worldModel.entity.column.name')}</div>
              <div>{t('worldModel.entity.column.surface')}</div>
              <div>{t('worldModel.entity.column.truth')}</div>
              <div className="text-center">{t('worldModel.entity.column.visibility')}</div>
              <div />
            </div>
            <DndContext collisionDetection={closestCenter} onDragEnd={handleDragEnd}>
              <SortableContext items={entity.attributes.map(a => a.id)} strategy={verticalListSortingStrategy}>
                {entity.attributes.map(attr => (
                  <SortableAttributeRow
                    key={attr.id}
                    novelId={novelId}
                    entityId={resolvedEntityId}
                    attribute={attr}
                  />
                ))}
              </SortableContext>
            </DndContext>
          </div>
        </div>
      </div>

      <ConfirmDialog
        open={allowDelete && showDeleteConfirm}
        title={t('worldModel.entity.delete')}
        description={t('worldModel.entity.deleteConfirm')}
        tone="destructive"
        onConfirm={handleDelete}
        onClose={() => setShowDeleteConfirm(false)}
      />
    </div>
  )
}
