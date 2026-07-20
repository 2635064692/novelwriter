import type { Edge, Node } from '@xyflow/react'
import type { AssetNode, PipelineCheckpointResponse } from '@/types/pipeline'
import { GRAPHITI_INGEST_ASSET_KEYS } from './constants'

export type PipelineAssetNodeData = {
  assetKey: string
  label: string
  status: string
  outputId: number | null
  error: string | null
  isSelected: boolean
}

const NODE_W = 200
const NODE_GAP = 48
const NODE_Y = 80

function shortLabel(key: string): string {
  return key.split('/').pop() || key
}

export function buildGraphFromCheckpoints(opts: {
  checkpointSummary: PipelineCheckpointResponse | null | undefined
  assetNodes?: AssetNode[] | null
  selectedAssetKey?: string | null
  skippedAssets?: string[]
}): { nodes: Node<PipelineAssetNodeData>[]; edges: Edge[] } {
  const order =
    opts.checkpointSummary?.asset_order?.length
      ? opts.checkpointSummary.asset_order
      : [...GRAPHITI_INGEST_ASSET_KEYS]

  const cpMap = new Map(
    (opts.checkpointSummary?.checkpoints ?? []).map((c) => [c.dagster_asset_key, c]),
  )
  const skipped = new Set(opts.skippedAssets ?? [])
  const parentMap = new Map<string, string[]>()
  for (const n of opts.assetNodes ?? []) {
    parentMap.set(n.key, n.parents)
  }

  const nodes: Node<PipelineAssetNodeData>[] = order.map((assetKey, i) => {
    const cp = cpMap.get(assetKey)
    let status = cp?.status ?? 'missing'
    if (skipped.has(assetKey) && status === 'completed') status = 'skipped'
    return {
      id: assetKey,
      type: 'pipelineAsset',
      position: { x: i * (NODE_W + NODE_GAP), y: NODE_Y },
      data: {
        assetKey,
        label: shortLabel(assetKey),
        status,
        outputId: cp?.output?.id ?? null,
        error: cp?.error ?? null,
        isSelected: opts.selectedAssetKey === assetKey,
      },
      draggable: false,
      connectable: false,
    }
  })

  const keySet = new Set(order)
  const edges: Edge[] = []
  for (const key of order) {
    const parents = parentMap.get(key) ?? []
    const linked = parents.filter((p) => keySet.has(p))
    if (linked.length === 0) {
      const idx = order.indexOf(key)
      if (idx > 0) {
        const prev = order[idx - 1]
        edges.push({
          id: `${prev}->${key}`,
          source: prev,
          target: key,
          type: 'smoothstep',
          animated: false,
        })
      }
    } else {
      for (const p of linked) {
        edges.push({
          id: `${p}->${key}`,
          source: p,
          target: key,
          type: 'smoothstep',
          animated: false,
        })
      }
    }
  }

  return { nodes, edges }
}
