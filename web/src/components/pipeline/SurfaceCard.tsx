import * as React from 'react'
import { cn } from '@/lib/utils'

/**
 * Light-theme surface card for the Pipeline viewer.
 * Token-driven via --nw-* CSS variables (see web/src/index.css), no blur/glass.
 */
export function SurfaceCard({
  className,
  hoverable,
  ...props
}: React.HTMLAttributes<HTMLDivElement> & { hoverable?: boolean }) {
  return (
    <div
      className={cn(
        'rounded-[var(--nw-radius-card)] border border-[hsl(var(--nw-border-subtle))] bg-[hsl(var(--nw-surface))] shadow-[var(--nw-shadow-card)]',
        hoverable && 'transition-shadow hover:shadow-[var(--nw-shadow-hover)]',
        className,
      )}
      {...props}
    />
  )
}
