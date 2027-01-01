/**
 * Keeps the page still while a video call is live (Vimal's live test, 28 Dec). The call lives in the
 * visit page, so leaving the page hangs up on the patient. While a call is live:
 *
 *   a link or button to another screen   opens it in a new tab; the call stays in this one;
 *   the browser's Back and Forward       stay here, and say the call is still open;
 *   reload, or closing the tab           the browser asks first.
 *
 * One guard around the router, so a screen added later is covered without knowing about calls.
 */
import { useContext, useEffect, useMemo, useRef, type ReactNode } from 'react'
import { UNSAFE_NavigationContext as NavigationContext, type To } from 'react-router-dom'

import { useUI } from '@/store/ui'

import { CALL_OPEN, inLiveCall } from '../telehealth/liveCall'

const say = (title: string, detail?: string) => useUI.getState().toast({ tone: 'info', title, detail })

/** Where this entry sits in the tab's history (React Router keeps it as `idx`), to undo a Back or Forward. */
const entryIndex = (state: unknown = window.history.state) => (state as { idx?: number } | null)?.idx

export function LiveCallGuard({ children }: { children: ReactNode }) {
  const context = useContext(NavigationContext)
  const here = useRef(entryIndex())

  const guarded = useMemo(() => {
    const inner = context.navigator
    const leaves = (to: To) => new URL(inner.createHref(to), window.location.href).pathname !== window.location.pathname
    return {
      ...context,
      // The history's own getters (location, action) stay readable through the prototype.
      navigator: Object.assign(Object.create(inner) as typeof inner, {
        push: (...args: Parameters<typeof inner.push>) => {
          if (!inLiveCall() || !leaves(args[0])) {
            inner.push(...args)
            here.current = entryIndex()
            return
          }
          const tab = window.open(inner.createHref(args[0]), '_blank')
          if (tab) say('Opened in a new tab', 'Your video call stays open in this one.')
          else say(CALL_OPEN)
        },
        replace: (...args: Parameters<typeof inner.replace>) => {
          if (!inLiveCall() || !leaves(args[0])) {
            inner.replace(...args)
            here.current = entryIndex()
            return
          }
          say(CALL_OPEN)
        },
        go: (delta: number) => {
          if (!inLiveCall()) return inner.go(delta)
          say(CALL_OPEN)
        },
      }),
    }
  }, [context])

  useEffect(() => {
    let undoing = false
    const onPop = (e: PopStateEvent) => {
      const to = entryIndex(e.state)
      if (undoing) {
        undoing = false
        e.stopImmediatePropagation()
        return
      }
      if (!inLiveCall()) {
        here.current = to
        return
      }
      // The router never hears of it; the address goes back to this page's.
      e.stopImmediatePropagation()
      say(CALL_OPEN)
      if (here.current !== undefined && to !== undefined && to !== here.current) {
        undoing = true
        window.history.go(here.current - to)
      }
    }
    const onUnload = (e: BeforeUnloadEvent) => {
      if (!inLiveCall()) return
      e.preventDefault()
      e.returnValue = ''
    }
    window.addEventListener('popstate', onPop, true)
    window.addEventListener('beforeunload', onUnload)
    return () => {
      window.removeEventListener('popstate', onPop, true)
      window.removeEventListener('beforeunload', onUnload)
    }
  }, [])

  return <NavigationContext.Provider value={guarded}>{children}</NavigationContext.Provider>
}
