/**
 * SHRI_HEALTH: the one line under or over everything AI wrote or found (Vimal, 30 Dec): no model,
 * version, licence or other technical detail anywhere on a screen; those are on the Credits page.
 */

import { cn } from '../lib/cn'

export const AI_NOTICE = 'Research use only, not for diagnosis.'

export function AiNotice({ className }: { className?: string }) {
  return <p className={cn('text-[13px]/[1.45] font-semibold text-sh-warn-fg', className)}>{AI_NOTICE}</p>
}
