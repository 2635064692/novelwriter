import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { QueryClientProvider } from '@tanstack/react-query'
import { UiLocaleProvider } from '@/contexts/UiLocaleContext'
import { ContinuationResultsStage } from '@/components/studio/stages/ContinuationResultsStage'
import { createTestQueryClient } from './helpers'

const mockUseAuth = vi.fn()
const streamContinuation = vi.fn()

vi.mock('@/contexts/AuthContext', () => ({
  useAuth: (...args: unknown[]) => mockUseAuth(...args),
}))

vi.mock('@/services/api', () => ({
  api: {
    getContinuations: vi.fn(),
    createChapter: vi.fn(),
    submitFeedback: vi.fn(),
  },
  streamContinuation: (...args: unknown[]) => streamContinuation(...args),
  ApiError: class ApiError extends Error {
    status: number
    constructor(status: number, message: string) {
      super(message)
      this.status = status
    }
  },
}))

vi.mock('@/hooks/novel/useCreateChapter', () => ({
  useCreateChapter: () => ({ mutate: vi.fn(), isPending: false }),
}))

describe('ContinuationResultsStage stream start', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockUseAuth.mockReturnValue({
      user: { feedback_submitted: false },
      refreshQuota: vi.fn().mockResolvedValue(undefined),
    })
    streamContinuation.mockImplementation(async function* () {
      // hang until aborted; we only care about call count
      await new Promise(() => {})
    })
  })

  it('starts streamContinuation once after the deferred mount tick', async () => {
    const queryClient = createTestQueryClient()
    render(
      <UiLocaleProvider>
        <QueryClientProvider client={queryClient}>
          <MemoryRouter
            initialEntries={[
              {
                pathname: '/novel/1',
                search: '?stage=results',
                state: {
                  novelId: 1,
                  streamParams: { num_versions: 1, prompt: 'go' },
                },
              },
            ]}
          >
            <Routes>
              <Route
                path="/novel/:novelId"
                element={(
                  <ContinuationResultsStage
                    novelId={1}
                    activeChapterNum={1}
                    showInjectionSummaryRail={false}
                    onToggleInjectionSummaryRail={vi.fn()}
                    onDebugChange={vi.fn()}
                  />
                )}
              />
            </Routes>
          </MemoryRouter>
        </QueryClientProvider>
      </UiLocaleProvider>,
    )

    // Synchronous phase: deferred setTimeout(0) has not fired yet.
    expect(streamContinuation).not.toHaveBeenCalled()

    await waitFor(() => {
      expect(streamContinuation).toHaveBeenCalledTimes(1)
    })
  })
})
