import { useCallback, useMemo } from 'react'
import {
  ReactFlow,
  Background,
  BackgroundVariant,
  Controls,
  type NodeMouseHandler,
  type Node,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import type { AssetNode, PipelineCheckpointResponse } from '@/types/pipeline'
import { buildGraphFromCheckpoints, type PipelineAssetNodeData } from '@/lib/pipeline/buildGraphFromCheckpoints'
import { PipelineAssetNode } from './PipelineAssetNode'
import { SurfaceCard } from './SurfaceCard'

const nodeTypes = { pipelineAsset: PipelineAssetNode }

export function PipelineRunGraph({
  checkpointSummary,
  assetNodes,
  selectedAssetKey,
  skippedAssets,
  onSelectAsset,
}: {
  checkpointSummary: PipelineCheckpointResponse | null | undefined
  assetNodes?: AssetNode[] | null
  selectedAssetKey?: string | null
  skippedAssets?: string[]
  onSelectAsset: (assetKey: string, data: PipelineAssetNodeData) => void
}) {
  const { nodes, edges } = useMemo(
    () =>
      buildGraphFromCheckpoints({
        checkpointSummary,
        assetNodes,
        selectedAssetKey,
        skippedAssets,
      }),
    [checkpointSummary, assetNodes, selectedAssetKey, skippedAssets],
  )

  const onNodeClick: NodeMouseHandler = useCallback(
    (_evt, node) => {
      const n = node as Node<PipelineAssetNodeData>
      onSelectAsset(n.id, n.data)
    },
    [onSelectAsset],
  )

  if (!checkpointSummary && nodes.length === 0) {
    return (
      <SurfaceCard className="flex h-48 items-center justify-center text-sm text-[hsl(var(--nw-text-secondary))]">
        暂无节点状态
      </SurfaceCard>
    )
  }

  return (
    <SurfaceCard className="overflow-hidden p-0">
      <div className="border-b border-[hsl(var(--nw-border-subtle))] px-4 py-2">
        <h3 className="text-sm font-medium text-[hsl(var(--nw-text-primary))]">节点图</h3>
        <p className="text-xs text-[hsl(var(--nw-text-secondary))]">
          只读运行态 · 点击节点查看产物
        </p>
      </div>
      <div className="h-[280px] w-full">
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={nodeTypes}
          onNodeClick={onNodeClick}
          nodesDraggable={false}
          nodesConnectable={false}
          elementsSelectable
          panOnDrag
          zoomOnScroll
          fitView
          proOptions={{ hideAttribution: true }}
          minZoom={0.4}
          maxZoom={1.5}
        >
          <Background variant={BackgroundVariant.Dots} gap={16} size={1} />
          <Controls showInteractive={false} />
        </ReactFlow>
      </div>
    </SurfaceCard>
  )
}
