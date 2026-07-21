import { describe, expect, it, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { QueryClientProvider } from '@tanstack/react-query'
import { UiLocaleProvider } from '@/contexts/UiLocaleContext'
import { ContinuationSetupStage } from '@/components/studio/stages/ContinuationSetupStage'
import { createTestQueryClient } from './helpers'
import '@/lib/uiMessagePacks/novel'

const mockNavigate = vi.fn()

vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<typeof import('react-router-dom')>('react-router-dom')
  return {
    ...actual,
    useNavigate: () => mockNavigate,
  }
})

vi.mock('@/services/api', () => ({
  api: {
    getChapter: vi.fn().mockResolvedValue({
      id: 1,
      novel_id: 7,
      chapter_number: 12,
      title: 'Ch12',
      content: '正文',
      source_chapter_label: null,
      source_chapter_number: null,
      created_at: '2026-01-01',
      updated_at: null,
    }),
  },
}))

function renderStage(opts?: {
  graphitiHalt?: Parameters<typeof ContinuationSetupStage>[0]['graphitiHalt']
  onGenerate?: () => void
}) {
  const onGenerate = opts?.onGenerate ?? vi.fn()
  const client = createTestQueryClient()
  render(
    <QueryClientProvider client={client}>
      <UiLocaleProvider>
        <MemoryRouter>
          <ContinuationSetupStage
            novelId={7}
            chapterNum={12}
            chapterReference="第12章"
            instruction=""
            onInstructionChange={() => {}}
            selectedLength="3000"
            onSelectedLengthChange={() => {}}
            advancedOpen={false}
            onAdvancedOpenChange={() => {}}
            contextChapters="5"
            onContextChaptersChange={() => {}}
            numVersions="1"
            onNumVersionsChange={() => {}}
            temperature="0.8"
            onTemperatureChange={() => {}}
            onGenerate={onGenerate}
            graphitiHalt={opts?.graphitiHalt ?? null}
            latestChapterNum={12}
          />
        </MemoryRouter>
      </UiLocaleProvider>
    </QueryClientProvider>,
  )
  return { onGenerate }
}

describe('ContinuationSetupStage graphiti halt (V1 banner)', () => {
  beforeEach(() => {
    mockNavigate.mockReset()
  })

  it('keeps generate enabled when there is no halt', async () => {
    const user = userEvent.setup()
    const { onGenerate } = renderStage()
    const btn = screen.getByTestId('studio-generate-button')
    expect(btn).not.toBeDisabled()
    expect(screen.queryByTestId('graphiti-halt-banner')).toBeNull()
    await user.click(btn)
    expect(onGenerate).toHaveBeenCalled()
  })

  it('shows banner, disables CTA, and links to pipeline when latest ingest halted', async () => {
    const user = userEvent.setup()
    const { onGenerate } = renderStage({
      graphitiHalt: {
        blocked: true,
        job_kind: 'ingest',
        chapter_number: 12,
        requires_manual_retry: true,
        message: 'retry exhausted',
      },
    })

    expect(screen.getByTestId('graphiti-halt-banner')).toBeInTheDocument()
    const btn = screen.getByTestId('studio-generate-button')
    expect(btn).toBeDisabled()
    expect(btn).toHaveTextContent(/入图熔断|Continue blocked|暂不可续写/i)

    await user.click(screen.getByTestId('graphiti-halt-open-pipeline'))
    expect(mockNavigate).toHaveBeenCalledWith(expect.stringMatching(/\/novel\/7\/pipeline/))
    expect(onGenerate).not.toHaveBeenCalled()
  })

  it('does not disable continue for delete-only halt', async () => {
    const user = userEvent.setup()
    const { onGenerate } = renderStage({
      graphitiHalt: {
        blocked: true,
        job_kind: 'delete',
        chapter_number: 12,
        requires_manual_retry: true,
      },
    })
    expect(screen.queryByTestId('graphiti-halt-banner')).toBeNull()
    expect(screen.getByTestId('studio-generate-button')).not.toBeDisabled()
    await user.click(screen.getByTestId('studio-generate-button'))
    expect(onGenerate).toHaveBeenCalled()
  })
})
