/**
 * W17 slice 4 (#635): the visit workspace's side panel. Clicking a chart item (a result, an image,
 * a past note) opens it here, beside the visit, without leaving it (Vimal's spec, 7691606971).
 * One item at a time: opening another replaces it. Esc or Close shuts it and focus goes back to the
 * item that opened it. The panel is a labelled region, not a modal, so the visit stays usable.
 */

import { X } from 'lucide-react'
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'

import { Card, Icon } from '../ui/primitives'

export interface SidePanelItem {
  /** What the panel shows, for its heading and its accessible name. */
  title: string
  content: ReactNode
}

interface SidePanelApi {
  open: (item: SidePanelItem) => void
  close: () => void
  current: SidePanelItem | null
}

const Ctx = createContext<SidePanelApi | null>(null)

/** Holds the one open item for the workspace; `useSidePanel()` opens and closes it. */
export function SidePanelProvider({ children }: { children: ReactNode }) {
  const [current, setCurrent] = useState<SidePanelItem | null>(null)
  const opener = useRef<HTMLElement | null>(null)
  const open = useCallback((item: SidePanelItem) => {
    if (document.activeElement instanceof HTMLElement && !document.activeElement.closest('[data-side-panel]')) opener.current = document.activeElement
    setCurrent(item)
  }, [])
  const close = useCallback(() => {
    setCurrent(null)
    const back = opener.current
    opener.current = null
    // After the panel is gone, so the item that opened it gets the focus back.
    setTimeout(() => back?.focus(), 0)
  }, [])
  const api = useMemo(() => ({ open, close, current }), [open, close, current])
  return <Ctx.Provider value={api}>{children}</Ctx.Provider>
}

export function useSidePanel(): SidePanelApi {
  const api = useContext(Ctx)
  if (!api) throw new Error('useSidePanel needs a SidePanelProvider')
  return api
}

/** The panel itself; renders nothing while no item is open. */
export function SidePanel() {
  const { current, close } = useSidePanel()
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    if (current) heading.current?.focus()
  }, [current])
  if (!current) return null
  return (
    <section
      aria-label={current.title}
      data-side-panel=""
      className="min-w-0"
      onKeyDown={(ev) => {
        if (ev.key === 'Escape') {
          ev.stopPropagation()
          close()
        }
      }}
    >
      <Card>
        <header className="mb-[10px] flex items-center gap-[10px]">
          <h2 ref={heading} tabIndex={-1} className="min-w-0 flex-1 truncate text-[17px] font-medium text-sh-text outline-none">
            {current.title}
          </h2>
          <button type="button" onClick={close} className="inline-flex min-h-[44px] items-center gap-[6px] rounded-full px-[12px] text-[14px] font-semibold text-sh-text-2 hover:text-sh-text">
            <Icon icon={X} size={16} />
            Close
          </button>
        </header>
        {current.content}
      </Card>
    </section>
  )
}
