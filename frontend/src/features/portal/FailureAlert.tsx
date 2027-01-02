import { useEffect, useRef, type ReactNode } from 'react'
import { Alert } from '../../design-system'

/**
 * A failed request no field explains: the reason and what to do next. Focus moves to it and it
 * scrolls into view each time it appears, so it is never missed above a long form.
 */
export function FailureAlert({ title, tone = 'critical', children, actions }: { title: string; tone?: 'critical' | 'warning'; children: ReactNode; actions?: ReactNode }) {
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    box.current?.focus({ preventScroll: true })
    box.current?.scrollIntoView?.({ block: 'center' })
  }, [])
  return (
    <div ref={box} tabIndex={-1} className="rounded-lg outline-none focus-visible:ring-2 focus-visible:ring-critical-fg">
      <Alert tone={tone} title={title} actions={actions} assertive>
        {children}
      </Alert>
    </div>
  )
}
