import { describe, it, expect, vi, beforeEach } from 'vitest'
import { act, renderHook, waitFor } from '@testing-library/react'
import { createQueryClientWrapper, createTestQueryClient } from './helpers'
import type { GraphCatalogPage, GraphEntity } from '@/types/api'

const listGraphCatalog = vi.fn()
const getGraphEntity = vi.fn()

vi.mock('@/services/api', () => ({
  worldApi: {
    listGraphCatalog: (...args: unknown[]) => listGraphCatalog(...args),
    getGraphEntity: (...args: unknown[]) => getGraphEntity(...args),
    listGraphNodes: vi.fn(),
    listGraphEdges: vi.fn(),
    getGraphSeed: vi.fn(),
  },
}))

import {
  flattenGraphCatalogItems,
  useWorldGraphCatalog,
  useWorldGraphEntity,
} from '@/hooks/world/useWorldGraph'

function entity(id: string, name: string): GraphEntity {
  return {
    id,
    novel_id: 1,
    name,
    entity_type: 'Character',
    description: '',
    aliases: [],
    origin: 'worldgen',
    worldpack_pack_id: null,
    worldpack_key: null,
    status: 'confirmed',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  }
}

describe('flattenGraphCatalogItems', () => {
  it('dedupes by id across pages', () => {
    const a = entity('a', 'A')
    const b = entity('b', 'B')
    const flat = flattenGraphCatalogItems({
      pages: [
        { items: [a, b], next_cursor: 'c1', has_more: true },
        { items: [b, entity('c', 'C')], next_cursor: null, has_more: false },
      ],
      pageParams: [null, 'c1'],
    })
    expect(flat.map((e) => e.id)).toEqual(['a', 'b', 'c'])
  })
})

describe('useWorldGraphCatalog', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('loads first page and flattens items', async () => {
    const page1: GraphCatalogPage = {
      items: [entity('1', 'One'), entity('2', 'Two')],
      next_cursor: 'c1',
      has_more: true,
    }
    listGraphCatalog.mockResolvedValueOnce(page1)

    const { result } = renderHook(() => useWorldGraphCatalog(1), {
      wrapper: createQueryClientWrapper(createTestQueryClient()),
    })

    await waitFor(() => expect(result.current.isSuccess).toBe(true))
    expect(result.current.items).toHaveLength(2)
    expect(listGraphCatalog).toHaveBeenCalledWith(1, {
      cursor: null,
      q: null,
      entity_type: null,
    })
    expect(result.current.hasNextPage).toBe(true)
  })

  it('fetchNextPage passes cursor and merges pages', async () => {
    listGraphCatalog
      .mockResolvedValueOnce({
        items: [entity('1', 'One')],
        next_cursor: 'c1',
        has_more: true,
      } satisfies GraphCatalogPage)
      .mockResolvedValueOnce({
        items: [entity('1', 'One'), entity('2', 'Two')],
        next_cursor: null,
        has_more: false,
      } satisfies GraphCatalogPage)

    const { result } = renderHook(() => useWorldGraphCatalog(1), {
      wrapper: createQueryClientWrapper(createTestQueryClient()),
    })

    await waitFor(() => expect(result.current.isSuccess).toBe(true))
    await act(async () => {
      await result.current.fetchNextPage()
    })

    await waitFor(() => expect(result.current.items.map((e) => e.id)).toEqual(['1', '2']))
    expect(listGraphCatalog).toHaveBeenNthCalledWith(2, 1, {
      cursor: 'c1',
      q: null,
      entity_type: null,
    })
    expect(result.current.hasNextPage).toBe(false)
  })

  it('resets when q / entityType change (no stale cursor)', async () => {
    listGraphCatalog
      .mockResolvedValueOnce({
        items: [entity('1', 'One')],
        next_cursor: 'c1',
        has_more: true,
      })
      .mockResolvedValueOnce({
        items: [entity('2', 'Two')],
        next_cursor: null,
        has_more: false,
      })
      .mockResolvedValueOnce({
        items: [entity('9', 'Alice')],
        next_cursor: null,
        has_more: false,
      })

    const { result, rerender } = renderHook(
      ({ q, entityType }: { q?: string | null; entityType?: string | null }) =>
        useWorldGraphCatalog(1, { q, entityType }),
      {
        initialProps: { q: null as string | null, entityType: null as string | null },
        wrapper: createQueryClientWrapper(createTestQueryClient()),
      },
    )

    await waitFor(() => expect(result.current.items).toHaveLength(1))
    await act(async () => {
      await result.current.fetchNextPage()
    })
    await waitFor(() => expect(result.current.items).toHaveLength(2))

    rerender({ q: 'Alice', entityType: 'Character' })

    await waitFor(() =>
      expect(listGraphCatalog).toHaveBeenCalledWith(1, {
        cursor: null,
        q: 'Alice',
        entity_type: 'Character',
      }),
    )
    await waitFor(() => expect(result.current.items.map((e) => e.id)).toEqual(['9']))
  })

  it('keeps page1 when fetchNextPage fails', async () => {
    listGraphCatalog
      .mockResolvedValueOnce({
        items: [entity('1', 'One')],
        next_cursor: 'c1',
        has_more: true,
      })
      .mockRejectedValueOnce(new Error('boom'))

    const { result } = renderHook(() => useWorldGraphCatalog(1), {
      wrapper: createQueryClientWrapper(createTestQueryClient()),
    })

    await waitFor(() => expect(result.current.isSuccess).toBe(true))
    await act(async () => {
      await result.current.fetchNextPage().catch(() => undefined)
    })

    expect(result.current.items.map((e) => e.id)).toEqual(['1'])
    await waitFor(() => {
      expect(
        result.current.isFetchNextPageError || result.current.isError || result.current.failureCount > 0,
      ).toBe(true)
    })
  })

  it('retries fetchNextPage after failure and appends page2', async () => {
    listGraphCatalog
      .mockResolvedValueOnce({
        items: [entity('1', 'One')],
        next_cursor: 'c1',
        has_more: true,
      })
      .mockRejectedValueOnce(new Error('boom'))
      .mockResolvedValueOnce({
        items: [entity('2', 'Two')],
        next_cursor: null,
        has_more: false,
      })

    const { result } = renderHook(() => useWorldGraphCatalog(1), {
      wrapper: createQueryClientWrapper(createTestQueryClient()),
    })

    await waitFor(() => expect(result.current.isSuccess).toBe(true))
    await act(async () => {
      await result.current.fetchNextPage().catch(() => undefined)
    })
    expect(result.current.items.map((e) => e.id)).toEqual(['1'])

    await act(async () => {
      await result.current.fetchNextPage()
    })
    await waitFor(() => expect(result.current.items.map((e) => e.id)).toEqual(['1', '2']))
    expect(result.current.hasNextPage).toBe(false)
  })

  it('first page failure yields isError and empty items', async () => {
    listGraphCatalog.mockRejectedValueOnce(new Error('503'))

    const { result } = renderHook(() => useWorldGraphCatalog(1), {
      wrapper: createQueryClientWrapper(createTestQueryClient()),
    })

    await waitFor(() => expect(result.current.isError).toBe(true))
    expect(result.current.items).toEqual([])
  })

  it('does not fetch next when has_more is false', async () => {
    listGraphCatalog.mockResolvedValueOnce({
      items: [entity('1', 'One')],
      next_cursor: null,
      has_more: false,
    })

    const { result } = renderHook(() => useWorldGraphCatalog(1), {
      wrapper: createQueryClientWrapper(createTestQueryClient()),
    })

    await waitFor(() => expect(result.current.isSuccess).toBe(true))
    expect(result.current.hasNextPage).toBe(false)
    await act(async () => {
      await result.current.fetchNextPage()
    })
    expect(listGraphCatalog).toHaveBeenCalledTimes(1)
  })

  it('isolates query cache by novelId/q/entityType (TC-FE-014)', async () => {
    listGraphCatalog.mockImplementation(async (novelId: number, params?: { q?: string | null; entity_type?: string | null }) => {
      const tag = `${novelId}:${params?.q ?? ''}:${params?.entity_type ?? ''}`
      return {
        items: [entity(tag, tag)],
        next_cursor: null,
        has_more: false,
      } satisfies GraphCatalogPage
    })

    const wrapper = createQueryClientWrapper(createTestQueryClient())
    const a = renderHook(() => useWorldGraphCatalog(1, { q: 'Alice', entityType: 'Character' }), { wrapper })
    const b = renderHook(() => useWorldGraphCatalog(2, { q: 'Bob', entityType: 'Faction' }), { wrapper })

    await waitFor(() => expect(a.result.current.isSuccess).toBe(true))
    await waitFor(() => expect(b.result.current.isSuccess).toBe(true))
    expect(a.result.current.items.map((e) => e.id)).toEqual(['1:Alice:Character'])
    expect(b.result.current.items.map((e) => e.id)).toEqual(['2:Bob:Faction'])
    expect(listGraphCatalog).toHaveBeenCalledWith(1, {
      cursor: null,
      q: 'Alice',
      entity_type: 'Character',
    })
    expect(listGraphCatalog).toHaveBeenCalledWith(2, {
      cursor: null,
      q: 'Bob',
      entity_type: 'Faction',
    })
  })
})

describe('useWorldGraphEntity', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('point-reads entity and does not call catalog', async () => {
    const e = entity('uuid-x', 'X')
    getGraphEntity.mockResolvedValueOnce(e)

    const { result } = renderHook(() => useWorldGraphEntity(1, 'uuid-x'), {
      wrapper: createQueryClientWrapper(createTestQueryClient()),
    })

    await waitFor(() => expect(result.current.data?.id).toBe('uuid-x'))
    expect(getGraphEntity).toHaveBeenCalledWith(1, 'uuid-x')
    expect(listGraphCatalog).not.toHaveBeenCalled()
  })

  it('does not request when entityId is null', async () => {
    const { result } = renderHook(() => useWorldGraphEntity(1, null), {
      wrapper: createQueryClientWrapper(createTestQueryClient()),
    })
    expect(result.current.fetchStatus).toBe('idle')
    expect(getGraphEntity).not.toHaveBeenCalled()
  })

  it('point-reads entity even when catalog was never loaded', async () => {
    const e = entity('deep-uuid', 'Deep')
    getGraphEntity.mockResolvedValueOnce(e)
    const { result } = renderHook(() => useWorldGraphEntity(1, 'deep-uuid'), {
      wrapper: createQueryClientWrapper(createTestQueryClient()),
    })
    await waitFor(() => expect(result.current.data?.name).toBe('Deep'))
    expect(listGraphCatalog).not.toHaveBeenCalled()
  })
})
