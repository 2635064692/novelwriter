import { useCallback, useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import { worldApi } from '@/services/api'
import type { GraphSeedPayload, WorldEntity, WorldRelationship } from '@/types/api'

const graphKeys = {
  seed: (novelId: number) => ['world', novelId, 'graph', 'seed'] as const,
  nodes: (novelId: number, centerUuid: string) =>
    ['world', novelId, 'graph', 'nodes', centerUuid] as const,
  edges: (novelId: number, centerUuid: string) =>
    ['world', novelId, 'graph', 'edges', centerUuid] as const,
}

export function useWorldGraphSeed(novelId: number) {
  return useQuery({
    queryKey: graphKeys.seed(novelId),
    queryFn: () => worldApi.getGraphSeed(novelId),
    enabled: Number.isFinite(novelId) && novelId > 0,
  })
}

export function useWorldGraph(novelId: number, centerUuid: string | null) {
  const enabled =
    Number.isFinite(novelId) && novelId > 0 && typeof centerUuid === 'string' && centerUuid.length > 0

  const nodesQuery = useQuery({
    queryKey: graphKeys.nodes(novelId, centerUuid ?? ''),
    queryFn: () => worldApi.listGraphNodes(novelId, centerUuid!),
    enabled,
  })

  const edgesQuery = useQuery({
    queryKey: graphKeys.edges(novelId, centerUuid ?? ''),
    queryFn: () => worldApi.listGraphEdges(novelId, centerUuid!),
    enabled,
  })

  const nodes: WorldEntity[] = nodesQuery.data?.items ?? []
  const edges: WorldRelationship[] = edgesQuery.data?.items ?? []

  const nodeUuidById = useMemo(() => {
    const map: Record<string, string> = { ...(nodesQuery.data?.uuid_by_id ?? {}) }
    return map
  }, [nodesQuery.data?.uuid_by_id])

  const edgeUuidById = useMemo(
    () => edgesQuery.data?.uuid_by_id ?? {},
    [edgesQuery.data?.uuid_by_id],
  )

  const uuidOf = useCallback(
    (pseudoId: number): string | null => {
      const key = String(pseudoId)
      return nodeUuidById[key] ?? null
    },
    [nodeUuidById],
  )

  return {
    nodes,
    edges,
    nodeUuidById,
    edgeUuidById,
    uuidOf,
    isLoading: enabled && (nodesQuery.isLoading || edgesQuery.isLoading),
    isError: nodesQuery.isError || edgesQuery.isError,
    nodesQuery,
    edgesQuery,
  }
}

export type { GraphSeedPayload }
