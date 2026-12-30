/**
 * SHRI_HEALTH: what stands in a picture's place while it loads and when it can't: never an empty box
 * (Vimal, 30 Dec). It says it is loading at once; when loading takes long it says so and offers
 * Retry; a failure says so and offers Retry.
 */

import { RefreshCw, TriangleAlert } from 'lucide-react'
import { useEffect, useState } from 'react'

import { cn } from '../lib/cn'
import { Icon, Pill } from '../ui/primitives'

/** After this long without a picture, loading counts as stalled (ms). */
export const STALLED_AFTER = 10_000

/** Whether `waiting` has lasted longer than STALLED_AFTER; `key` starts it over. */
export function useStalled(waiting: boolean, key?: unknown): boolean {
  const [stalled, setStalled] = useState(false)
  useEffect(() => {
    setStalled(false)
    if (!waiting) return
    const t = setTimeout(() => setStalled(true), STALLED_AFTER)
    return () => clearTimeout(t)
  }, [waiting, key])
  return stalled
}

export function PictureLoading({ what, onRetry, className }: { what: string; onRetry?: () => void; className?: string }) {
  const stalled = useStalled(true)
  return (
    <div role="status" className={cn('flex w-full flex-col items-center justify-center gap-[12px] rounded-[16px] bg-sh-inner px-[16px] text-center text-[14px] text-sh-text-2', className)}>
      <span aria-hidden="true" className="size-[28px] rounded-full border-[3px] border-sh-line border-t-sh-text-2 motion-safe:animate-spin" />
      {stalled ? `${what} is taking longer than usual.` : `Loading ${what.charAt(0).toLowerCase()}${what.slice(1)}…`}
      {stalled && onRetry && <Retry onRetry={onRetry} />}
    </div>
  )
}

export function PictureFailed({ what, onRetry, className }: { what: string; onRetry: () => void; className?: string }) {
  return (
    <div role="alert" className={cn('flex w-full flex-col items-center justify-center gap-[12px] rounded-[16px] bg-sh-inner px-[16px] text-center text-[14px] text-sh-text', className)}>
      <Icon icon={TriangleAlert} size={22} />
      {what} couldn’t be loaded.
      <Retry onRetry={onRetry} />
    </div>
  )
}

export function Retry({ onRetry }: { onRetry: () => void }) {
  return (
    <Pill variant="primary" size="lg" icon={RefreshCw} onClick={onRetry}>
      Retry
    </Pill>
  )
}
