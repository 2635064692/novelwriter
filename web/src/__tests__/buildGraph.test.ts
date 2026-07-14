import { describe, it, expect } from 'vitest'
import { buildGraph } from '@/components/world-model/relationships/starGraphLayout'
import type {
  GraphEntitiesPayload,
  GraphRelationshipsPayload,
  WorldEntity,
  WorldRelationship,
} from '@/types/api'

const entity = (id: number, name: string): WorldEntity => ({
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

const rel = (id: number, src: number, tgt: number, label = 'rel'): WorldRelationship => ({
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

/** Simulate Wire1 unpack: hook only feeds items (number ids) into buildGraph. */
function unpackWire1(
  nodesPayload: GraphEntitiesPayload,
  edgesPayload: GraphRelationshipsPayload,
): { centerId: number; entities: WorldEntity[]; relationships: WorldRelationship[] } {
  const entities = nodesPayload.items
  const relationships = edgesPayload.items
  const centerId = entities[0]?.id
  if (typeof centerId !== 'number') {
    throw new Error('center pseudo id missing')
  }
  return { centerId, entities, relationships }
}

describe('buildGraph', () => {
  it('deduplicates peers with multiple edges to same entity', () => {
    const entities = new Map([[1, entity(1, 'A')], [2, entity(2, 'B')]])
    const rels = [rel(10, 1, 2, '师徒'), rel(11, 1, 2, '仇敌')]
    const { nodes, edges } = buildGraph(1, rels, entities)
    expect(nodes).toHaveLength(2) // center + 1 peer
    expect(edges).toHaveLength(2) // 2 edges
  })

  it('deduplicates bidirectional edges (A→B + B→A)', () => {
    const entities = new Map([[1, entity(1, 'A')], [2, entity(2, 'B')]])
    const rels = [rel(10, 1, 2), rel(11, 2, 1)]
    const { nodes } = buildGraph(1, rels, entities)
    expect(nodes).toHaveLength(2)
    const ids = nodes.map(n => n.id)
    expect(new Set(ids).size).toBe(2)
  })

  it('defensively handles self-referencing relationship without duplicate node IDs', () => {
    const entities = new Map([[1, entity(1, 'A')]])
    const rels = [rel(10, 1, 1, '自引用')]
    const { nodes, edges } = buildGraph(1, rels, entities)
    expect(edges).toHaveLength(1)
    const ids = nodes.map(n => n.id)
    expect(new Set(ids).size).toBe(ids.length)
  })

  it('handles entity with zero relationships', () => {
    const entities = new Map([[1, entity(1, 'A')]])
    const { nodes, edges } = buildGraph(1, [], entities)
    expect(nodes).toHaveLength(1) // center only
    expect(edges).toHaveLength(0)
  })

  it('handles many peers without duplicate node IDs', () => {
    const entries: [number, WorldEntity][] = [[1, entity(1, 'Center')]]
    const rels: WorldRelationship[] = []
    for (let i = 2; i <= 22; i++) {
      entries.push([i, entity(i, `E${i}`)])
      rels.push(rel(i * 10, 1, i))
    }
    const entities = new Map(entries)
    const { nodes } = buildGraph(1, rels, entities)
    const ids = nodes.map(n => n.id)
    expect(new Set(ids).size).toBe(ids.length)
  })

  it('expands radius when peer count is large to avoid overlap', () => {
    const makeGraph = (peerCount: number) => {
      const entries: [number, WorldEntity][] = [[1, entity(1, 'Center')]]
      const rels: WorldRelationship[] = []
      for (let i = 2; i <= peerCount + 1; i++) {
        entries.push([i, entity(i, `E${i}`)])
        rels.push(rel(i * 10, 1, i))
      }
      return buildGraph(1, rels, new Map(entries))
    }
    const small = makeGraph(3)
    const large = makeGraph(20)
    const bbox = (nodes: { position: { x: number } }[]) => {
      const xs = nodes.map(n => n.position.x)
      return Math.max(...xs) - Math.min(...xs)
    }
    expect(bbox(large.nodes)).toBeGreaterThan(bbox(small.nodes))
  })

  it('keeps number pseudo ids (Path A): React Flow node ids are String(number), never uuid', () => {
    const centerPseudo = 1847293847
    const peerPseudo = 992348112
    const entities = new Map([
      [centerPseudo, entity(centerPseudo, 'Center')],
      [peerPseudo, entity(peerPseudo, 'Peer')],
    ])
    const rels = [rel(551122, centerPseudo, peerPseudo, '盟友')]
    const { nodes, edges } = buildGraph(centerPseudo, rels, entities)

    expect(nodes.map((n) => n.id)).toEqual(
      expect.arrayContaining([String(centerPseudo), String(peerPseudo)]),
    )
    for (const n of nodes) {
      expect(n.id).toMatch(/^-?\d+$/)
      expect(n.id).not.toMatch(/[a-f0-9]{8}-[a-f0-9]{4}-/i)
    }
    expect(edges[0]?.source).toBe(String(centerPseudo))
    expect(edges[0]?.target).toBe(String(peerPseudo))
    expect(typeof centerPseudo).toBe('number')
    expect(typeof rels[0].source_id).toBe('number')
    expect(typeof rels[0].target_id).toBe('number')
  })

  it('Wire1 unpack: items + uuid_by_id → number-id entityMap links edges', () => {
    const nodesPayload: GraphEntitiesPayload = {
      items: [
        entity(1001, 'Hero'),
        entity(1002, 'Mentor'),
        entity(1003, 'Rival'),
      ],
      uuid_by_id: {
        '1001': 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
        '1002': '11111111-2222-3333-4444-555555555555',
        '1003': '99999999-8888-7777-6666-555555555555',
      },
    }
    const edgesPayload: GraphRelationshipsPayload = {
      items: [
        rel(2001, 1001, 1002, '师徒'),
        rel(2002, 1001, 1003, '敌对'),
      ],
      uuid_by_id: {
        '2001': 'edge-uuid-1',
        '2002': 'edge-uuid-2',
      },
    }

    const { centerId, entities, relationships } = unpackWire1(nodesPayload, edgesPayload)
    // uuid_by_id is hook-only; must not be required by buildGraph
    expect(typeof centerId).toBe('number')
    expect(centerId).toBe(1001)

    const entityMap = new Map(entities.map((e) => [e.id, e] as const))
    const { nodes, edges } = buildGraph(centerId, relationships, entityMap)

    expect(nodes).toHaveLength(3)
    expect(edges).toHaveLength(2)
    expect(nodes.every((n) => entityMap.has(Number(n.id)))).toBe(true)
    for (const e of edges) {
      expect(entityMap.has(Number(e.source))).toBe(true)
      expect(entityMap.has(Number(e.target))).toBe(true)
      expect(e.source).toBe(String(centerId))
    }
    // uuid strings must not appear as node/edge endpoints
    const uuidValues = Object.values(nodesPayload.uuid_by_id)
    for (const n of nodes) {
      expect(uuidValues).not.toContain(n.id)
    }
  })
})
