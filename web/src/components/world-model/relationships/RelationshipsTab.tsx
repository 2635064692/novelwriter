import { useEffect, useMemo, useRef, useState } from 'react'
import { cn } from '@/lib/utils'
import {
  useCreateRelationship,
  useUpdateRelationship,
  useDeleteRelationship,
  useConfirmRelationships,
} from '@/hooks/world/useRelationships'
import { useWorldGraph, useWorldGraphSeed } from '@/hooks/world/useWorldGraph'
import { useUiLocale } from '@/contexts/UiLocaleContext'
import { StarGraph } from './StarGraph'
import { RelationshipInspector } from './RelationshipInspector'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { BottomSheet } from '@/components/world-model/shared/BottomSheet'
import type { GraphEntity, GraphRelationship, UpdateRelationshipRequest } from '@/types/api'

function RelationshipsGraphSection({
  centerId,
  relationships,
  entities,
  onSelectEntity,
  onUpdate,
  onConfirm,
  onDelete,
  selectedRelationshipId,
}: {
  centerId: string
  relationships: GraphRelationship[]
  entities: GraphEntity[]
  onSelectEntity: (id: string) => void
  onUpdate: (relId: string | number, data: UpdateRelationshipRequest) => void
  onConfirm: (relId: string | number) => void
  onDelete: (relId: string | number) => void
  selectedRelationshipId?: string | null
}) {
  const [selectedRelIdState, setSelectedRelId] = useState<string | null>(() => selectedRelationshipId ?? null)

  const selectedRelId = selectedRelIdState !== null
    && relationships.some((relationship) => relationship.id === selectedRelIdState)
    ? selectedRelIdState
    : null

  const effectiveSelectedRel = selectedRelId
    ? (relationships.find((r) => r.id === selectedRelId) ?? null)
    : null

  return (
    <>
      <div className="flex-1 min-h-0">
        <StarGraph
          centerId={centerId}
          relationships={relationships}
          entities={entities}
          onSelectEntity={onSelectEntity}
          onSelectEdge={(rel) => setSelectedRelId(rel.id)}
          selectedRelId={selectedRelId}
          onClearSelection={() => setSelectedRelId(null)}
        />
      </div>
      <RelationshipInspector
        key={effectiveSelectedRel?.id ?? 'none'}
        rel={effectiveSelectedRel}
        entities={entities}
        onUpdate={onUpdate}
        onConfirm={onConfirm}
        onDelete={onDelete}
      />
    </>
  )
}

export function RelationshipsTab({
  novelId,
  selectedEntityId,
  onSelectEntity,
  selectedRelationshipId,
  creating: creatingProp,
  onCreatingChange,
}: {
  novelId: number
  selectedEntityId: string | null
  onSelectEntity: (id: string) => void
  selectedRelationshipId?: number | string | null
  creating?: boolean
  onCreatingChange?: (open: boolean) => void
}) {
  const { t } = useUiLocale()
  const seedQuery = useWorldGraphSeed(novelId)
  const [centerId, setCenterId] = useState<string | null>(selectedEntityId)

  useEffect(() => {
    if (selectedEntityId) {
      setCenterId(selectedEntityId)
      return
    }
    if (centerId !== null) return
    const seed = seedQuery.data
    if (!seed?.id) return
    setCenterId(seed.id)
  }, [seedQuery.data, centerId, selectedEntityId])

  const { nodes, edges, isLoading } = useWorldGraph(novelId, centerId)

  // SQL write hooks remain for create sheet; gate returns 403 in read-only period.
  const createRel = useCreateRelationship(novelId)
  const updateRel = useUpdateRelationship(novelId)
  const deleteRel = useDeleteRelationship(novelId)
  const confirmRels = useConfirmRelationships(novelId)

  const [creatingInternal, setCreatingInternal] = useState(false)
  const creatingControlled = typeof creatingProp === 'boolean' && typeof onCreatingChange === 'function'
  const creating = creatingControlled ? creatingProp : creatingInternal
  const setCreating = creatingControlled ? onCreatingChange : setCreatingInternal
  const [newTargetId, setNewTargetId] = useState<string | ''>('')
  const [newLabel, setNewLabel] = useState('')
  const [targetSearch, setTargetSearch] = useState('')
  const targetSearchRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (!creating) return
    requestAnimationFrame(() => targetSearchRef.current?.focus())
  }, [creating])

  const entities = nodes
  const relationships = edges

  const filteredTargets = useMemo(() => {
    const q = targetSearch.trim().toLowerCase()
    return entities
      .filter((e) => e.id !== centerId)
      .filter((e) => {
        if (!q) return true
        return (
          e.name.toLowerCase().includes(q) ||
          (e.description ?? '').toLowerCase().includes(q) ||
          e.aliases?.some((a) => a.toLowerCase().includes(q))
        )
      })
  }, [entities, centerId, targetSearch])

  const sourceName = useMemo(
    () => entities.find((e) => e.id === centerId)?.name,
    [entities, centerId],
  )

  const selectedTarget = useMemo(() => {
    if (!newTargetId) return null
    return entities.find((e) => e.id === newTargetId) ?? null
  }, [entities, newTargetId])

  const handleSelectEntity = (id: string) => {
    setCenterId(id)
    onSelectEntity(id)
  }

  // Graph edge ids are uuid strings; SQL mutate hooks expect number — no-op for graph ids.
  const handleUpdate = (_relId: string | number, _data: UpdateRelationshipRequest) => {
    // Write gate period: graph-sourced edges are not SQL-mutable.
  }

  const handleConfirm = (_relId: string | number) => {}

  const handleDelete = (_relId: string | number) => {}

  const handleCreate = () => {
    // Graph Path U: create still hits SQL API (int ids) — disabled under write gate.
    if (centerId === null || newTargetId === '' || !newLabel) return
    void createRel
    void updateRel
    void deleteRel
    void confirmRels
  }

  if (seedQuery.isLoading || (centerId !== null && isLoading)) {
    return (
      <div className="flex-1 flex items-center justify-center text-muted-foreground">
        {t('worldModel.relationship.empty')}
      </div>
    )
  }

  if (centerId === null) {
    return (
      <div className="flex-1 flex items-center justify-center text-muted-foreground">
        {t('worldModel.relationship.empty')}
      </div>
    )
  }

  return (
    <div className="flex-1 min-h-0 flex flex-col p-4 overflow-hidden">
      <div className="flex-1 min-h-0 rounded-2xl border border-[var(--nw-glass-border)] bg-[var(--nw-glass-bg)] backdrop-blur-2xl overflow-hidden flex flex-col">
        <RelationshipsGraphSection
          key={`${centerId}:${selectedRelationshipId ?? 'none'}`}
          centerId={centerId}
          relationships={relationships}
          entities={entities}
          onSelectEntity={handleSelectEntity}
          onUpdate={handleUpdate}
          onConfirm={handleConfirm}
          onDelete={handleDelete}
          selectedRelationshipId={null}
        />
      </div>
      <BottomSheet open={creating} onClose={() => setCreating(false)}>
        <div className="space-y-3">
          <div className="space-y-0.5">
            <h3 className="font-semibold">{t('worldModel.relationship.new')}</h3>
            <div className="text-xs text-muted-foreground">
              {t('worldModel.relationship.fromTo', {
                source: sourceName ?? centerId,
                target: selectedTarget?.name ?? t('worldModel.relationship.selectTargetFallback'),
              })}
            </div>
          </div>
          <div className="space-y-2">
            <Input
              ref={targetSearchRef}
              placeholder={t('worldModel.relationship.searchTargetPlaceholder')}
              value={targetSearch}
              onChange={(e) => setTargetSearch(e.target.value)}
              className="h-9 text-sm bg-transparent border-[var(--nw-glass-border)] text-foreground placeholder:text-muted-foreground/70 focus-visible:ring-accent focus-visible:ring-offset-0"
            />

            <div className="max-h-64 overflow-y-auto rounded-xl border border-[var(--nw-glass-border)] bg-[var(--nw-glass-bg)] backdrop-blur-2xl p-1">
              {filteredTargets.map((e) => (
                <button
                  key={e.id}
                  type="button"
                  className={cn(
                    'w-full text-left rounded-lg px-3 py-2 text-sm transition-colors',
                    newTargetId === e.id
                      ? 'bg-[var(--nw-glass-bg-hover)] border border-[var(--nw-glass-border-hover)]'
                      : 'border border-transparent hover:bg-[var(--nw-glass-bg-hover)]',
                  )}
                  onClick={() => setNewTargetId(e.id)}
                >
                  <div className="flex items-center gap-2">
                    <div className="font-medium text-foreground truncate flex-1">{e.name}</div>
                    <div className="text-xs text-muted-foreground shrink-0">{e.entity_type}</div>
                    {newTargetId === e.id ? (
                      <div className="text-xs text-[hsl(var(--color-accent))] shrink-0">✓</div>
                    ) : null}
                  </div>
                  {e.description ? (
                    <div className="text-xs text-muted-foreground line-clamp-1">{e.description}</div>
                  ) : null}
                </button>
              ))}
              {filteredTargets.length === 0 ? (
                <div className="px-3 py-2 text-xs text-muted-foreground">{t('worldModel.relationship.noMatchingTargets')}</div>
              ) : null}
            </div>
          </div>
          <input
            className="w-full rounded border border-[var(--nw-glass-border)] bg-[var(--nw-glass-bg)] backdrop-blur-xl px-3 py-1.5 text-sm text-foreground placeholder:text-muted-foreground/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-0"
            placeholder={t('worldModel.relationship.labelPlaceholder')}
            value={newLabel}
            onChange={(e) => setNewLabel(e.target.value)}
          />
          <div className="flex justify-end gap-2">
            <Button variant="outline" size="sm" onClick={() => setCreating(false)}>{t('dialog.cancel')}</Button>
            <Button size="sm" onClick={handleCreate} disabled>{t('dialog.confirm')}</Button>
          </div>
        </div>
      </BottomSheet>
    </div>
  )
}
