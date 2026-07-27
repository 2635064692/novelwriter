import { useMemo } from 'react'
import { useInfiniteQuery, useQuery, type InfiniteData } from '@tanstack/react-query'
import { worldApi } from '@/services/api'
import type { GraphCatalogPage, GraphEntity, GraphRelationship } from '@/types/api'

export type GraphCatalogFilters = {
  q?: string | null
  entityType?: string | null
}

const graphKeys = {
  catalog: (novelId: number, q?: string | null, entityType?: string | null) =>
    ['worldGraphCatalog', novelId, q ?? '', entityType ?? ''] as const,
  entity: (novelId: number, entityId: string) =>
    ['world', novelId, 'graph', 'entity', entityId] as const,
  seed: (novelId: number) => ['world', novelId, 'graph', 'seed'] as const,
  nodes: (novelId: number, centerUuid: string) =>
    ['world', novelId, 'graph', 'nodes', centerUuid] as const,
  edges: (novelId: number, centerUuid: string) =>
    ['world', novelId, 'graph', 'edges', centerUuid] as const,
}

export function flattenGraphCatalogItems(
  data: InfiniteData<GraphCatalogPage> | undefined,
): GraphEntity[] {
  if (!data?.pages?.length) return []
  const seen = new Set<string>()
  const out: GraphEntity[] = []
  for (const page of data.pages) {
    for (const item of page.items ?? []) {
      if (!item?.id || seen.has(item.id)) continue
      seen.add(item.id)
      out.push(item)
    }
  }
  return out
}

export function useWorldGraphCatalog(
  novelId: number,
  filters: GraphCatalogFilters = {},
) {
  const q = filters.q?.trim() || null
  const entityType = filters.entityType?.trim() || null

  const query = useInfiniteQuery({
    queryKey: graphKeys.catalog(novelId, q, entityType),
    queryFn: ({ pageParam }) =>
      worldApi.listGraphCatalog(novelId, {
        cursor: pageParam,
        q,
        entity_type: entityType,
      }),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    enabled: Number.isFinite(novelId) && novelId > 0,
  })

  const items = useMemo(
    () => flattenGraphCatalogItems(query.data),
    [query.data],
  )

  return { ...query, items }
}

export function useWorldGraphEntity(novelId: number, entityId: string | null) {
  return useQuery({
    queryKey: graphKeys.entity(novelId, entityId ?? ''),
    queryFn: () => worldApi.getGraphEntity(novelId, entityId!),
    enabled:
      Number.isFinite(novelId) &&
      novelId > 0 &&
      typeof entityId === 'string' &&
      entityId.length > 0,
  })
}

export function useWorldGraphSeed(novelId: number) {
  return useQuery({
    queryKey: graphKeys.seed(novelId),
    queryFn: () => worldApi.getGraphSeed(novelId),
    enabled: Number.isFinite(novelId) && novelId > 0,
  })
}

export function useWorldGraph(novelId: number, centerId: string | null) {
  const enabled =
    Number.isFinite(novelId) && novelId > 0 && typeof centerId === 'string' && centerId.length > 0

  const nodesQuery = useQuery({
    queryKey: graphKeys.nodes(novelId, centerId ?? ''),
    queryFn: () => worldApi.listGraphNodes(novelId, centerId!),
    enabled,
  })

  const edgesQuery = useQuery({
    queryKey: graphKeys.edges(novelId, centerId ?? ''),
    queryFn: () => worldApi.listGraphEdges(novelId, centerId!),
    enabled,
  })

  const nodes: GraphEntity[] = nodesQuery.data ?? []
  const edges: GraphRelationship[] = edgesQuery.data ?? []

  return {
    nodes,
    edges,
    isLoading: enabled && (nodesQuery.isLoading || edgesQuery.isLoading),
    isError: nodesQuery.isError || edgesQuery.isError,
    nodesQuery,
    edgesQuery,
  }
}
