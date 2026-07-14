import { describe, it, expect } from 'vitest'
import { buildGraph } from '@/components/world-model/relationships/starGraphLayout'
import type { GraphEntity, GraphRelationship } from '@/types/api'

const entity = (id: string, name: string): GraphEntity => ({
  id,
  name,
  entity_type: 'Character',
  novel_id: 1,
  status: 'confirmed',
  description: '',
  aliases: [],
  origin: 'manual',
  worldpack_pack_id: null,
  worldpack_key: null,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
})

const rel = (id: string, src: string, tgt: string, label = 'rel'): GraphRelationship => ({
  id,
  source_id: src,
  target_id: tgt,
  label,
  novel_id: 1,
  visibility: 'active',
  status: 'draft',
  description: '',
  origin: 'manual',
  worldpack_pack_id: null,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
})

describe('buildGraph', () => {
  it('deduplicates peers with multiple edges to same entity', () => {
    const entities = new Map([['1', entity('1', 'A')], ['2', entity('2', 'B')]])
    const rels = [rel('10', '1', '2', '师徒'), rel('11', '1', '2', '仇敌')]
    const { nodes, edges } = buildGraph('1', rels, entities)
    expect(nodes).toHaveLength(2)
    expect(edges).toHaveLength(2)
  })

  it('deduplicates bidirectional edges (A→B + B→A)', () => {
    const entities = new Map([['1', entity('1', 'A')], ['2', entity('2', 'B')]])
    const rels = [rel('10', '1', '2'), rel('11', '2', '1')]
    const { nodes } = buildGraph('1', rels, entities)
    expect(nodes).toHaveLength(2)
    const ids = nodes.map(n => n.id)
    expect(new Set(ids).size).toBe(2)
  })

  it('defensively handles self-referencing relationship without duplicate node IDs', () => {
    const entities = new Map([['1', entity('1', 'A')]])
    const rels = [rel('10', '1', '1', '自引用')]
    const { nodes, edges } = buildGraph('1', rels, entities)
    expect(edges).toHaveLength(1)
    const ids = nodes.map(n => n.id)
    expect(new Set(ids).size).toBe(ids.length)
  })

  it('handles entity with zero relationships', () => {
    const entities = new Map([['1', entity('1', 'A')]])
    const { nodes, edges } = buildGraph('1', [], entities)
    expect(nodes).toHaveLength(1)
    expect(edges).toHaveLength(0)
  })

  it('handles many peers without duplicate node IDs', () => {
    const entries: [string, GraphEntity][] = [['1', entity('1', 'Center')]]
    const rels: GraphRelationship[] = []
    for (let i = 2; i <= 22; i++) {
      const id = String(i)
      entries.push([id, entity(id, `E${i}`)])
      rels.push(rel(String(i * 10), '1', id))
    }
    const entities = new Map(entries)
    const { nodes } = buildGraph('1', rels, entities)
    const ids = nodes.map(n => n.id)
    expect(new Set(ids).size).toBe(ids.length)
  })

  it('expands radius when peer count is large to avoid overlap', () => {
    const makeGraph = (peerCount: number) => {
      const entries: [string, GraphEntity][] = [['1', entity('1', 'Center')]]
      const rels: GraphRelationship[] = []
      for (let i = 2; i <= peerCount + 1; i++) {
        const id = String(i)
        entries.push([id, entity(id, `E${i}`)])
        rels.push(rel(String(i * 10), '1', id))
      }
      return buildGraph('1', rels, new Map(entries))
    }
    const small = makeGraph(3)
    const large = makeGraph(20)
    const bbox = (nodes: { position: { x: number } }[]) => {
      const xs = nodes.map(n => n.position.x)
      return Math.max(...xs) - Math.min(...xs)
    }
    expect(bbox(large.nodes)).toBeGreaterThan(bbox(small.nodes))
  })

  it('uses uuid string ids as React Flow node ids (Path U)', () => {
    const center = 'aaaaaaaa-bbbb-cccc-dddd-111111111111'
    const peer = 'bbbbbbbb-cccc-dddd-eeee-222222222222'
    const entities = new Map([
      [center, entity(center, 'Center')],
      [peer, entity(peer, 'Peer')],
    ])
    const rels = [rel('edge-1', center, peer, '盟友')]
    const { nodes, edges } = buildGraph(center, rels, entities)

    expect(nodes.map((n) => n.id)).toEqual(expect.arrayContaining([center, peer]))
    expect(edges[0]?.source).toBe(center)
    expect(edges[0]?.target).toBe(peer)
    expect(typeof rels[0].source_id).toBe('string')
  })
})
