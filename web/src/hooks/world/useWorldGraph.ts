import { useQuery } from '@tanstack/react-query'
import { worldApi } from '@/services/api'
import type { GraphEntity, GraphRelationship } from '@/types/api'

const graphKeys = {
  catalog: (novelId: number) => ['world', novelId, 'graph', 'catalog'] as const,
  seed: (novelId: number) => ['world', novelId, 'graph', 'seed'] as const,
  nodes: (novelId: number, centerUuid: string) =>
    ['world', novelId, 'graph', 'nodes', centerUuid] as const,
  edges: (novelId: number, centerUuid: string) =>
    ['world', novelId, 'graph', 'edges', centerUuid] as const,
}

export function useWorldGraphCatalog(novelId: number) {
  return useQuery({
    queryKey: graphKeys.catalog(novelId),
    queryFn: () => worldApi.listGraphCatalog(novelId),
    enabled: Number.isFinite(novelId) && novelId > 0,
  })
}

export function useWorldGraphEntity(novelId: number, entityId: string | null) {
  const catalog = useWorldGraphCatalog(novelId)
  const entity =
    entityId && catalog.data
      ? catalog.data.find((e) => e.id === entityId) ?? null
      : null
  return {
    ...catalog,
    data: entity,
    isLoading: catalog.isLoading,
  }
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
