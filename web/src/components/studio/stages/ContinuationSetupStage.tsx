// SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
// SPDX-License-Identifier: AGPL-3.0-only

import { useState } from 'react'
import { AlertTriangle, ChevronDown, ChevronUp, Sparkles } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { GlassCard } from '@/components/GlassCard'
import { AdvancedRow } from '@/components/workspace/AdvancedRow'
import { NwButton } from '@/components/ui/nw-button'
import { Textarea } from '@/components/ui/textarea'
import { PlainTextContent } from '@/components/ui/plain-text-content'
import { cn } from '@/lib/utils'
import { useUiLocale } from '@/contexts/UiLocaleContext'
import { novelKeys } from '@/hooks/novel/keys'
import { api } from '@/services/api'
import { LENGTH_OPTIONS } from '@/hooks/novel/useContinuationSetupState'
import type { GraphitiHaltState } from '@/types/api'
import {
  isLatestIngestHaltBlockingContinue,
  readGraphitiHaltChapterLabel,
} from '@/lib/graphitiHalt'

/**
 * Embeddable continuation-setup stage for the Studio center area.
 *
 * Pure presentation: all form state is owned by the parent via
 * `useContinuationSetupState`. This component mounts/unmounts freely
 * without losing user input.
 *
 * Layout V1 (`studio-inline-banner`): optional top banner when latest ingest
 * is halted; primary generate CTA stays in place and becomes disabled.
 */
export function ContinuationSetupStage({
  novelId,
  chapterNum,
  chapterReference,
  instruction,
  onInstructionChange,
  selectedLength,
  onSelectedLengthChange,
  advancedOpen,
  onAdvancedOpenChange,
  contextChapters,
  onContextChaptersChange,
  numVersions,
  onNumVersionsChange,
  temperature,
  onTemperatureChange,
  onGenerate,
  graphitiHalt = null,
  latestChapterNum = null,
}: {
  novelId: number
  chapterNum: number
  chapterReference: string | null
  instruction: string
  onInstructionChange: (next: string) => void
  selectedLength: string
  onSelectedLengthChange: (next: string) => void
  advancedOpen: boolean
  onAdvancedOpenChange: (next: boolean) => void
  contextChapters: string
  onContextChaptersChange: (next: string) => void
  numVersions: string
  onNumVersionsChange: (next: string) => void
  temperature: string
  onTemperatureChange: (next: string) => void
  onGenerate: () => void
  graphitiHalt?: GraphitiHaltState | null
  latestChapterNum?: number | null
}) {
  const { t } = useUiLocale()
  const navigate = useNavigate()
  const [forceClickHint, setForceClickHint] = useState<string | null>(null)
  const { data: chapter, isLoading: chapterLoading } = useQuery({
    queryKey: novelKeys.chapter(novelId, chapterNum),
    queryFn: () => api.getChapter(novelId, chapterNum),
  })

  const wordCount = chapter?.content?.length ?? 0
  const continueBlocked = isLatestIngestHaltBlockingContinue(graphitiHalt, latestChapterNum ?? chapterNum)
  const haltChapter = readGraphitiHaltChapterLabel(graphitiHalt)

  const openPipelineRetry = () => {
    const qs = new URLSearchParams()
    qs.set('from', `/novel/${novelId}?stage=write`)
    if (haltChapter) qs.set('chapter', haltChapter)
    navigate(`/novel/${novelId}/pipeline?${qs.toString()}`)
  }

  const handleGenerateClick = () => {
    if (continueBlocked) {
      setForceClickHint(t('continuation.setup.halt.toast409'))
      return
    }
    setForceClickHint(null)
    onGenerate()
  }

  return (
    <div className="flex flex-1 min-h-0 flex-col overflow-hidden">
      {continueBlocked ? (
        <div
          data-testid="graphiti-halt-banner"
          role="alert"
          className="shrink-0 border-b border-[hsl(var(--color-warning)/0.35)] bg-[hsl(var(--color-warning)/0.10)] px-6 py-3 lg:px-8"
        >
          <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
            <div className="flex min-w-0 gap-3">
              <AlertTriangle
                size={18}
                className="mt-0.5 shrink-0 text-[hsl(var(--color-warning))]"
                aria-hidden
              />
              <div className="min-w-0 space-y-1">
                <p className="text-sm font-semibold text-foreground">
                  {t('continuation.setup.halt.bannerTitle')}
                </p>
                <p className="text-sm text-muted-foreground">
                  {t('continuation.setup.halt.bannerBody', {
                    chapter: haltChapter,
                    message: graphitiHalt?.message ?? '',
                  })}
                </p>
                <p className="text-xs font-medium text-[hsl(var(--color-warning))]">
                  {t('continuation.setup.halt.manualRetryHint')}
                </p>
              </div>
            </div>
            <NwButton
              type="button"
              data-testid="graphiti-halt-open-pipeline"
              onClick={openPipelineRetry}
              variant="accentOutline"
              className="h-9 shrink-0 rounded-[10px] px-3 text-sm font-medium"
            >
              {t('continuation.setup.halt.openPipeline')}
            </NwButton>
          </div>
        </div>
      ) : null}

      <div className="flex flex-1 min-h-0 overflow-hidden">
        {/* Chapter Preview */}
        <div className="flex-1 min-w-0 flex flex-col gap-6 px-8 py-8 lg:px-12 overflow-hidden">
          <div className="flex items-center justify-between shrink-0">
            <GlassCard variant="control" className="rounded-xl px-4 py-2">
              <span className="text-sm font-medium text-foreground">
                {t('continuation.setup.basedOn', { chapter: chapterReference ?? `Ch. ${chapterNum}` })}
              </span>
            </GlassCard>
            <span className="text-sm text-muted-foreground">
              {t('continuation.setup.charCount', { count: wordCount })}
            </span>
          </div>

          <GlassCard className="flex-1 overflow-auto rounded-xl p-6 sm:p-8 nw-scrollbar-thin">
            <PlainTextContent
              isLoading={chapterLoading}
              content={chapter?.content}
              loadingLabel={t('continuation.setup.loadingChapter')}
              emptyLabel={t('continuation.setup.emptyChapter')}
            />
          </GlassCard>
        </div>

        {/* Parameter Panel */}
        <aside className="w-[420px] shrink-0 border-l border-[var(--nw-glass-border)] bg-[var(--nw-glass-bg)] backdrop-blur-2xl p-6 flex flex-col gap-6 overflow-auto nw-scrollbar-thin">
          <h2 className="font-mono text-base font-semibold text-foreground">
            {t('continuation.setup.title')}
          </h2>

          {/* Instruction */}
          <div className="space-y-2">
            <label className="text-sm font-medium text-foreground">
              {t('continuation.setup.instruction')}
            </label>
            <Textarea
              value={instruction}
              onChange={e => onInstructionChange(e.target.value)}
              placeholder={t('continuation.setup.instructionPlaceholder')}
              className="min-h-[80px] resize-none text-[13px] leading-relaxed bg-[var(--nw-glass-bg)] border-[var(--nw-glass-border)] text-foreground placeholder:text-muted-foreground/70 focus-visible:ring-accent focus-visible:ring-offset-0"
            />
          </div>

          {/* Length */}
          <div className="space-y-2">
            <label className="text-sm font-medium text-foreground">
              {t('continuation.setup.length')}
            </label>
            <div className="flex gap-2">
              {LENGTH_OPTIONS.map(opt => {
                const isDisabled = opt.disabled
                const isSelected = !isDisabled && selectedLength === opt.value
                return (
                  <button
                    key={opt.value}
                    type="button"
                    onClick={() => !isDisabled && onSelectedLengthChange(opt.value)}
                    disabled={isDisabled}
                    className={cn(
                      'flex-1 h-9 rounded-[10px] border text-sm font-mono transition-colors',
                      isDisabled
                        ? 'bg-muted/50 border-muted text-muted-foreground/40 cursor-not-allowed'
                        : isSelected
                        ? 'bg-[hsl(var(--accent)/0.12)] border-accent text-accent font-semibold'
                        : 'bg-[var(--nw-glass-bg)] border-[var(--nw-glass-border)] text-muted-foreground hover:bg-[var(--nw-glass-bg-hover)]'
                    )}
                  >
                    {opt.label}
                  </button>
                )
              })}
            </div>
          </div>

          {/* Advanced Toggle */}
          <button
            type="button"
            onClick={() => onAdvancedOpenChange(!advancedOpen)}
            className="w-full flex items-center justify-between py-2 text-sm font-medium text-muted-foreground transition-colors hover:text-foreground"
          >
            <span>{t('continuation.setup.advancedSettings')}</span>
            {advancedOpen ? (
              <ChevronUp size={14} className="text-muted-foreground" />
            ) : (
              <ChevronDown size={14} className="text-muted-foreground" />
            )}
          </button>

          {/* Advanced Panel */}
          <div
            className={cn(
              'grid transition-[grid-template-rows] duration-200',
              advancedOpen ? 'grid-rows-[1fr]' : 'grid-rows-[0fr]'
            )}
          >
            <div className="overflow-hidden">
              <GlassCard className="rounded-xl p-4 flex flex-col gap-4">
                <AdvancedRow label={t('continuation.setup.contextChapters')} desc="1–5" value={contextChapters} onChange={onContextChaptersChange} type="number" min={1} max={5} step={1} />
                <AdvancedRow label={t('continuation.setup.numVersions')} desc="1–2" value={numVersions} onChange={onNumVersionsChange} type="number" min={1} max={2} step={1} />
                <AdvancedRow label={t('continuation.setup.temperature')} desc="0.0–2.0" value={temperature} onChange={onTemperatureChange} type="number" min={0} max={2} step={0.1} />
              </GlassCard>
            </div>
          </div>

          <div className="flex-1" />

          {forceClickHint ? (
            <p
              data-testid="graphiti-halt-force-hint"
              className="text-xs text-[hsl(var(--color-danger))]"
              role="status"
            >
              {forceClickHint}
            </p>
          ) : null}

          {/* Generate Button — in-place disabled when latest ingest halted */}
          <NwButton
            data-testid="studio-generate-button"
            onClick={handleGenerateClick}
            disabled={!novelId || continueBlocked}
            variant="accent"
            className="w-full h-12 rounded-xl shadow-[0_4px_24px_hsl(var(--accent)/0.25)] text-[15px] font-semibold disabled:cursor-not-allowed disabled:opacity-50"
            title={continueBlocked ? t('continuation.setup.halt.generateDisabled') : undefined}
            aria-disabled={continueBlocked}
          >
            <Sparkles size={18} />
            {continueBlocked
              ? t('continuation.setup.halt.generateDisabled')
              : t('continuation.setup.generate')}
          </NwButton>
        </aside>
      </div>
    </div>
  )
}
