import { createElement, type ReactNode } from 'react'
import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Routes, Route } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { UiLocaleProvider } from '@/contexts/UiLocaleContext'
import { PipelinePage } from '@/pages/PipelinePage'

const getRuns = vi.fn()
const getAssets = vi.fn()

vi.mock('@/services/pipelineApi', () => ({
  pipelineApi: {
    getAssets: (...args: unknown[]) => getAssets(...args),
    getRuns: (...args: unknown[]) => getRuns(...args),
    getJobs: vi.fn(),
    triggerRun: vi.fn(),
  },
  streamRunEvents: async function* () {
    /* no-op stream for tests */
  },
}))

vi.mock('@/components/layout/PageShell', () => ({
  PageShell: ({ children }: { children: ReactNode }) => <div>{children}</div>,
}))

function renderPage(novelId = '42') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    createElement(
      MemoryRouter,
      { initialEntries: [`/novel/${novelId}/pipeline`] },
      createElement(
        UiLocaleProvider,
        null,
        createElement(
          QueryClientProvider,
          { client },
          createElement(
            Routes,
            null,
            createElement(Route, { path: '/novel/:novelId/pipeline', element: createElement(PipelinePage) }),
          ),
        ),
      ),
    ),
  )
}

describe('PipelinePage', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    getAssets.mockResolvedValue({ nodes: [] })
    getRuns.mockResolvedValue({ runs: [], next_cursor: null })
  })

  it('reads novelId from the route and reflects it in the title', async () => {
    renderPage('42')

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: /小说 #42 的流水线/ })).toBeInTheDocument()
    })
  })

  it('passes novel_id through to the runs API and query key for cache isolation', async () => {
    renderPage('42')

    await waitFor(() => {
      expect(getRuns).toHaveBeenCalledWith({ novel_id: 42 })
    })
  })

  it('omits novel_id from the runs call when no novelId is present', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      createElement(
        MemoryRouter,
        { initialEntries: ['/pipeline'] },
        createElement(
          UiLocaleProvider,
          null,
          createElement(
            QueryClientProvider,
            { client },
            createElement(
              Routes,
              null,
              createElement(Route, { path: '/pipeline', element: createElement(PipelinePage) }),
            ),
          ),
        ),
      ),
    )

    await waitFor(() => {
      expect(getRuns).toHaveBeenCalledWith(undefined)
    })
  })

  it('renders the empty-state copy when there are no runs', async () => {
    renderPage('42')

    expect(await screen.findByText('暂无运行记录')).toBeInTheDocument()
  })

  it('renders three pipeline tabs (lineage / runs / detail)', async () => {
    renderPage('42')

    await waitFor(() => expect(getRuns).toHaveBeenCalled())
    expect(screen.getByText('资产谱系')).toBeInTheDocument()
    expect(screen.getByText('运行列表')).toBeInTheDocument()
    expect(screen.getByText('运行详情')).toBeInTheDocument()
  })
})
