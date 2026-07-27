import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { UiLocaleProvider } from '@/contexts/UiLocaleContext'
import type { GraphEntity } from '@/types/api'
import { EntityNavigator } from '@/components/atlas/entities/EntityNavigator'
import '@/lib/uiMessagePacks/novel'

const fetchNextPage = vi.fn()
const refetch = vi.fn()

const catalogState = vi.hoisted(() => ({
  current: {
    items: [] as GraphEntity[],
    isLoading: false,
    isError: false,
    isFetchingNextPage: false,
    hasNextPage: false,
    isFetchNextPageError: false,
    fetchNextPage: (...args: unknown[]) => fetchNextPage(...args),
    refetch: (...args: unknown[]) => refetch(...args),
  },
  lastFilters: null as { q?: string | null; entityType?: string | null } | null,
}))

vi.mock('@/hooks/world/useWorldGraph', () => ({
  useWorldGraphCatalog: (_novelId: number, filters?: { q?: string | null; entityType?: string | null }) => {
    catalogState.lastFilters = filters ?? null
    return catalogState.current
  },
}))

function entity(id: string, name: string, entity_type = 'Character'): GraphEntity {
  return {
    id,
    novel_id: 1,
    name,
    entity_type,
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

function renderNav(props?: Partial<Parameters<typeof EntityNavigator>[0]>) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const onSelectEntity = vi.fn()
  render(
    <QueryClientProvider client={qc}>
      <UiLocaleProvider>
        <div style={{ height: 400 }}>
          <EntityNavigator
            novelId={1}
            selectedEntityId={null}
            onSelectEntity={onSelectEntity}
            {...props}
          />
        </div>
      </UiLocaleProvider>
    </QueryClientProvider>,
  )
  return { onSelectEntity }
}

describe('EntityNavigator', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    catalogState.lastFilters = null
    catalogState.current = {
      items: [],
      isLoading: false,
      isError: false,
      isFetchingNextPage: false,
      hasNextPage: false,
      isFetchNextPageError: false,
      fetchNextPage: (...args: unknown[]) => fetchNextPage(...args),
      refetch: (...args: unknown[]) => refetch(...args),
    }
  })

  it('shows skeleton while loading', () => {
    catalogState.current.isLoading = true
    renderNav()
    expect(screen.getByTestId('entity-list-loading')).toBeTruthy()
  })

  it('renders entity rows', () => {
    catalogState.current.items = [entity('a', 'Hero'), entity('b', 'Mentor')]
    renderNav()
    expect(screen.getByTestId('entity-row-a')).toHaveTextContent('Hero')
    expect(screen.getByTestId('entity-row-b')).toHaveTextContent('Mentor')
    expect(screen.getByTestId('entity-list-end')).toBeTruthy()
  })

  it('shows empty state', () => {
    renderNav()
    expect(screen.getByTestId('entity-list-empty')).toHaveTextContent('暂无实体')
  })

  it('selects entity on row click', async () => {
    catalogState.current.items = [entity('a', 'Hero')]
    const { onSelectEntity } = renderNav()
    await userEvent.click(screen.getByTestId('entity-row-a'))
    expect(onSelectEntity).toHaveBeenCalledWith('a')
  })

  it('applies selected highlight style on selected row (TC-FE-034)', () => {
    catalogState.current.items = [entity('a', 'Hero'), entity('b', 'Mentor')]
    const scrollIntoView = vi.fn()
    Element.prototype.scrollIntoView = scrollIntoView
    renderNav({ selectedEntityId: 'b' })
    const selected = screen.getByTestId('entity-row-b')
    const unselected = screen.getByTestId('entity-row-a')
    expect(selected.className).toContain('border-l-accent')
    expect(unselected.className).not.toContain('border-l-accent')
    expect(scrollIntoView).toHaveBeenCalled()
  })

  it('scroll near bottom triggers fetchNextPage once', () => {
    catalogState.current.items = [entity('a', 'Hero')]
    catalogState.current.hasNextPage = true
    renderNav()
    const list = screen.getByTestId('entity-list')
    Object.defineProperty(list, 'scrollHeight', { configurable: true, value: 1000 })
    Object.defineProperty(list, 'clientHeight', { configurable: true, value: 200 })
    Object.defineProperty(list, 'scrollTop', { configurable: true, value: 800 })
    fireEvent.scroll(list)
    expect(fetchNextPage).toHaveBeenCalledTimes(1)
  })

  it('shows load-more indicator without replacing rows', () => {
    catalogState.current.items = [entity('a', 'Hero')]
    catalogState.current.hasNextPage = true
    catalogState.current.isFetchingNextPage = true
    renderNav()
    expect(screen.getByTestId('entity-row-a')).toBeTruthy()
    expect(screen.getByTestId('entity-list-loading-more')).toBeTruthy()
    expect(screen.queryByTestId('entity-list-loading')).toBeNull()
  })

  it('keeps rows and offers retry when next page fails', async () => {
    catalogState.current.items = [entity('a', 'Hero')]
    catalogState.current.hasNextPage = true
    catalogState.current.isFetchNextPageError = true
    renderNav()
    expect(screen.getByTestId('entity-row-a')).toBeTruthy()
    await userEvent.click(screen.getByTestId('entity-list-load-more-retry'))
    expect(fetchNextPage).toHaveBeenCalled()
  })

  it('type chip sets single entity_type filter', async () => {
    catalogState.current.items = [entity('a', 'Hero')]
    renderNav()
    await userEvent.click(screen.getByTestId('entity-type-Character'))
    expect(catalogState.lastFilters?.entityType).toBe('Character')
    await userEvent.click(screen.getByTestId('entity-type-all'))
    expect(catalogState.lastFilters?.entityType).toBeNull()
  })

  it('debounces search into server q', async () => {
    catalogState.current.items = [entity('a', 'Hero')]
    renderNav()
    fireEvent.change(screen.getByTestId('entity-search'), { target: { value: 'Ali' } })
    expect(catalogState.lastFilters?.q ?? null).toBeFalsy()
    await waitFor(() => expect(catalogState.lastFilters?.q).toBe('Ali'), { timeout: 1500 })
  })

  it('shows initial error with retry', () => {
    catalogState.current.isError = true
    renderNav()
    expect(screen.getByTestId('entity-list-error')).toBeTruthy()
    fireEvent.click(screen.getByTestId('entity-list-retry'))
    expect(refetch).toHaveBeenCalled()
  })

  it('shows end indicator when no next page', () => {
    catalogState.current.items = [entity('a', 'Hero')]
    catalogState.current.hasNextPage = false
    renderNav()
    expect(screen.getByTestId('entity-list-end')).toBeTruthy()
  })

  it('does not fetchNext when hasNextPage is false on scroll', () => {
    catalogState.current.items = [entity('a', 'Hero')]
    catalogState.current.hasNextPage = false
    renderNav()
    const list = screen.getByTestId('entity-list')
    Object.defineProperty(list, 'scrollHeight', { configurable: true, value: 1000 })
    Object.defineProperty(list, 'clientHeight', { configurable: true, value: 200 })
    Object.defineProperty(list, 'scrollTop', { configurable: true, value: 800 })
    fireEvent.scroll(list)
    expect(fetchNextPage).not.toHaveBeenCalled()
  })

  it('shows filtered empty state with clear action', async () => {
    catalogState.current.items = []
    catalogState.lastFilters = { q: 'zzz', entityType: null }
    // simulate already-debounced filter by setting search via change + wait
    renderNav()
    fireEvent.change(screen.getByTestId('entity-search'), { target: { value: 'zzz' } })
    await waitFor(() => expect(catalogState.lastFilters?.q).toBe('zzz'), { timeout: 1500 })
    // empty with filter
    expect(screen.getByTestId('entity-list-empty')).toBeTruthy()
  })
})
