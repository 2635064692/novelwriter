import { createElement, type ReactNode } from 'react'
import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Routes, Route } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { UiLocaleProvider } from '@/contexts/UiLocaleContext'
import { PipelinePage } from '@/pages/PipelinePage'

const getRuns = vi.fn()
const getAssets = vi.fn()
const getJobs = vi.fn()
const getCheckpoints = vi.fn()
const triggerRun = vi.fn()

vi.mock('@/services/pipelineApi', () => ({
  pipelineApi: {
    getAssets: (...args: unknown[]) => getAssets(...args),
    getJobs: (...args: unknown[]) => getJobs(...args),
    getRuns: (...args: unknown[]) => getRuns(...args),
    getCheckpoints: (...args: unknown[]) => getCheckpoints(...args),
    triggerRun: (...args: unknown[]) => triggerRun(...args),
    getOutputById: vi.fn(),
    getOutputByScope: vi.fn(),
  },
  streamRunEvents: async function* () {
    /* no-op stream for tests */
  },
}))

vi.mock('@/components/layout/PageShell', () => ({
  PageShell: ({ children }: { children: ReactNode }) => <div>{children}</div>,
}))

vi.mock('@xyflow/react', () => ({
  ReactFlow: ({ children }: { children?: ReactNode }) => <div data-testid="react-flow">{children}</div>,
  Background: () => null,
  BackgroundVariant: { Dots: 'dots' },
  Controls: () => null,
  Handle: () => null,
  Position: { Left: 'left', Right: 'right' },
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
    getJobs.mockResolvedValue({ jobs: [] })
    getRuns.mockResolvedValue({ runs: [], next_cursor: null })
    getCheckpoints.mockResolvedValue({ asset_order: [], summary: { total: 0, by_status: {} }, checkpoints: [] })
    triggerRun.mockResolvedValue({
      run_id: null,
      success: true,
      status: 'queued',
      request_id: 'request-123',
      event_id: 99,
      asset_kind: 'graphiti',
      novel_id: 42,
      chapter_number: 3,
    })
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

  it('renders four pipeline tabs (workflows / lineage / runs / detail)', async () => {
    renderPage('42')

    await waitFor(() => expect(getRuns).toHaveBeenCalled())
    expect(screen.getByText('工作流')).toBeInTheDocument()
    expect(screen.getByText('资产谱系')).toBeInTheDocument()
    expect(screen.getByText('运行列表')).toBeInTheDocument()
    expect(screen.getByText('运行详情')).toBeInTheDocument()
  })

  it('shows registered workflows from the jobs API', async () => {
    getJobs.mockResolvedValue({
      jobs: [
        {
          name: 'writer_context_job',
          description: 'Assemble continuation writer context via Graphiti retrieval.',
          asset_selection: ['writer_context_asset'],
        },
      ],
    })

    renderPage('42')

    await waitFor(() => expect(getJobs).toHaveBeenCalled())
    await userEvent.click(screen.getByText('工作流'))

    expect(await screen.findByText('writer_context_job')).toBeInTheDocument()
    expect(screen.getByText('writer_context_asset')).toBeInTheDocument()
  })

  it('shows checkpoint summary details for the selected run', async () => {
    getRuns.mockResolvedValue({
      runs: [
        {
          run_id: 'run-12345678',
          job_name: 'graphiti_ingest_job',
          status: 'SUCCESS',
          tags: {},
          start_time: 1,
          end_time: 2,
          create_timestamp: null,
          novel_id: 42,
          asset_kind: 'graphiti',
          chapter_number: 3,
          job_status: 'completed',
          resume_from_asset: 'graphiti_ingest_result',
          skipped_assets: ['chapter_graph_payload'],
          last_failed_asset: 'chapter_graph_payload',
          asset_checkpoints: {
            novel_id: 42,
            chapter_number: 3,
            state_source: 'dagster',
            partition_key: 'novel-42/chapter-3',
            source_trigger_version: 'source-version-1234567890',
            materialized_data_version: 'materialized-version-1234567890',
            deleted: false,
            freshness: {
              status: 'fresh',
              age_seconds: 12,
              max_lag_seconds: 60,
            },
            asset_order: ['chapter_graph_payload', 'graphiti_ingest_result'],
            summary: { total: 2, by_status: { completed: 1, failed: 1 } },
            checkpoints: [
              {
                novel_id: 42,
                asset_kind: 'graphiti',
                chapter_number: 3,
                dagster_asset_key: 'chapter_graph_payload',
                status: 'completed',
                input_fingerprint: 'fp',
                dagster_run_id: 'run-12345678',
                attempt_count: 1,
                error: null,
                details: {},
                output: { id: 1, payload_hash: 'hash', serializer: 'json:v1', schema_version: 'graphiti-json-v1' },
                started_at: null,
                finished_at: null,
                updated_at: null,
              },
              {
                novel_id: 42,
                asset_kind: 'graphiti',
                chapter_number: 3,
                dagster_asset_key: 'graphiti_ingest_result',
                status: 'failed',
                input_fingerprint: 'fp',
                dagster_run_id: 'run-12345678',
                attempt_count: 2,
                error: 'neo4j failed',
                details: {},
                output: null,
                started_at: null,
                finished_at: null,
                updated_at: null,
              },
            ],
          },
        },
      ],
      next_cursor: null,
    })

    renderPage('42')
    await waitFor(() => expect(getRuns).toHaveBeenCalled())
    await userEvent.click(await screen.findByText('run-1234'))

    expect(await screen.findByText('Checkpoint Summary')).toBeInTheDocument()
    expect(screen.getByText('恢复起点')).toBeInTheDocument()
    expect(screen.getByText('最后失败资产')).toBeInTheDocument()
    expect(screen.getByText('节点图')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /Checkpoint Summary/i }))
    expect(screen.getByText('neo4j failed')).toBeInTheDocument()
    expect(screen.getByText('State Source')).toBeInTheDocument()
    expect(screen.getByText('dagster')).toBeInTheDocument()
    expect(screen.getByText('Partition')).toBeInTheDocument()
    expect(screen.getByText('novel-42/chapter-3')).toBeInTheDocument()
    expect(screen.getByText('Source Version')).toBeInTheDocument()
    expect(screen.getByText('source-versi…')).toBeInTheDocument()
    expect(screen.getByText('Materialized Version')).toBeInTheDocument()
    expect(screen.getByText('materialized…')).toBeInTheDocument()
    expect(screen.getByText('Freshness')).toBeInTheDocument()
    expect(screen.getByText('fresh')).toBeInTheDocument()
  })

  it('disables rerun when run succeeded with all checkpoints completed', async () => {
    getRuns.mockResolvedValue({
      runs: [
        {
          run_id: 'run-success1',
          job_name: 'graphiti_ingest_job',
          status: 'SUCCESS',
          tags: {},
          start_time: 1,
          end_time: 2,
          create_timestamp: null,
          novel_id: 42,
          asset_kind: 'graphiti',
          chapter_number: 3,
          job_status: 'completed',
          asset_checkpoints: {
            novel_id: 42,
            chapter_number: 3,
            asset_order: ['chapter_graph_payload'],
            summary: { total: 1, by_status: { completed: 1 } },
            checkpoints: [
              {
                novel_id: 42,
                asset_kind: 'graphiti',
                chapter_number: 3,
                dagster_asset_key: 'chapter_graph_payload',
                status: 'completed',
                input_fingerprint: 'fp',
                dagster_run_id: 'run-success1',
                attempt_count: 1,
                error: null,
                details: {},
                output: null,
                started_at: null,
                finished_at: null,
                updated_at: null,
              },
            ],
          },
        },
      ],
      next_cursor: null,
    })

    renderPage('42')
    await waitFor(() => expect(getRuns).toHaveBeenCalled())
    await userEvent.click(await screen.findByText('run-succ'))

    const rerunButton = await screen.findByRole('button', { name: '重跑本章' })
    expect(rerunButton).toBeDisabled()
    expect(screen.getByText(/全部资产已完成|运行已成功|不允许强制重跑/)).toBeInTheDocument()
  })

  it('triggers a chapter rerun from the run detail action', async () => {
    getRuns.mockResolvedValue({
      runs: [
        {
          run_id: 'run-12345678',
          job_name: 'graphiti_ingest_job',
          status: 'FAILURE',
          tags: {},
          start_time: 1,
          end_time: 2,
          create_timestamp: null,
          novel_id: 42,
          asset_kind: 'graphiti',
          chapter_number: 3,
          job_status: 'failed',
          resume_from_asset: 'graphiti_ingest_result',
          skipped_assets: [],
          last_failed_asset: 'graphiti_ingest_result',
          asset_checkpoints: null,
        },
      ],
      next_cursor: null,
    })

    renderPage('42')
    await waitFor(() => expect(getRuns).toHaveBeenCalled())
    await userEvent.click(await screen.findByText('run-1234'))

    const rerunButton = await screen.findByRole('button', { name: '重跑本章' })
    await userEvent.click(rerunButton)

    await waitFor(() => {
      expect(triggerRun).toHaveBeenCalledWith({
        asset_kind: 'graphiti',
        novel_id: 42,
        chapter_number: 3,
      })
    })
    expect(await screen.findByText(/重跑请求已排队/)).toHaveTextContent(
      '重跑请求已排队 · request request-123 · event 99',
    )
  })
})
