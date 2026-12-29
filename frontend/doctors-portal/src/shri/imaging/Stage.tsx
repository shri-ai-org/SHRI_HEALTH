/**
 * SHRI_HEALTH: the frame every scan and picture is looked at in, without leaving the page. The wheel
 * over the picture steps the slices and never moves the page (as the reading workstation's), Ctrl and
 * the wheel zoom; arrow keys step one, Page Up and Page Down ten, Home and End go to the ends; a
 * finger dragged up or down steps too; a zoomed picture drags to move. Full screen takes the picture
 * and its controls. It only looks: nothing is kept or written.
 */

import { Maximize2, Minimize2, RotateCcw, ZoomIn, ZoomOut } from 'lucide-react'
import { useCallback, useEffect, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from 'react'

import { cn } from '../lib/cn'
import { RoundButton } from '../ui/primitives'

const MIN_ZOOM = 1
const MAX_ZOOM = 8
/** A mouse notch is 100 or more; a trackpad sends many small moves, added up to one step. */
const WHEEL_STEP = 40
/** How far a finger moves for one slice, in px. */
const TOUCH_STEP = 10

const clampZoom = (z: number) => Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, z))

export function Stage({
  label,
  count,
  index,
  onIndex,
  children,
  overlay,
  controls,
  note,
  unit = 'Slice',
  height = 'h-[min(70vh,640px)] min-h-[320px]',
}: {
  /** What the picture is; the frame is a group with this name. */
  label: string
  count: number
  /** From 0. */
  index: number
  onIndex: (next: (current: number) => number) => void
  /** The canvas or image. */
  children: ReactNode
  /** Marks on the frame that don't zoom: the sides, "Loading". */
  overlay?: ReactNode
  /** Beside the zoom buttons: window presets, the outline's switch. */
  controls?: ReactNode
  note?: ReactNode
  /** What one step is called: a scan has slices, a report has pictures. */
  unit?: 'Slice' | 'Picture'
  height?: string
}) {
  const wrap = useRef<HTMLDivElement>(null)
  const frame = useRef<HTMLDivElement>(null)
  const [zoom, setZoom] = useState(1)
  const [pan, setPan] = useState<[number, number]>([0, 0])
  const [full, setFull] = useState(false)
  const drag = useRef<{ x: number; y: number; pan: [number, number]; steps: number } | null>(null)

  const go = useCallback((to: (i: number) => number) => onIndex((i) => Math.min(count - 1, Math.max(0, to(i)))), [count, onIndex])
  const zoomBy = useCallback((by: number) => {
    setZoom((z) => {
      const next = clampZoom(z * by)
      if (next === 1) setPan([0, 0])
      return next
    })
  }, [])
  const fit = () => {
    setZoom(1)
    setPan([0, 0])
  }

  // Not a React handler: it has to be able to stop the page from scrolling.
  useEffect(() => {
    const el = frame.current
    if (!el) return
    let turned = 0
    function onWheel(e: WheelEvent) {
      const by = e.deltaMode === 1 ? e.deltaY * 16 : e.deltaY
      if (e.ctrlKey || e.metaKey) {
        e.preventDefault()
        return zoomBy(by > 0 ? 0.9 : 1.1)
      }
      if (count < 2) return
      e.preventDefault()
      if (Math.sign(by) !== Math.sign(turned)) turned = 0
      turned += by
      if (Math.abs(turned) < WHEEL_STEP) return
      // Taken now: the move runs later, after `turned` is back to 0.
      const step = turned > 0 ? 1 : -1
      turned = 0
      go((i) => i + step)
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [count, go, zoomBy])

  useEffect(() => {
    const sync = () => setFull(wrap.current !== null && document.fullscreenElement === wrap.current)
    document.addEventListener('fullscreenchange', sync)
    return () => document.removeEventListener('fullscreenchange', sync)
  }, [])

  function onKey(e: KeyboardEvent) {
    if (e.ctrlKey || e.metaKey || e.altKey) return
    const moves: Record<string, (i: number) => number> = {
      ArrowUp: (i) => i - 1, ArrowLeft: (i) => i - 1, ArrowDown: (i) => i + 1, ArrowRight: (i) => i + 1,
      PageUp: (i) => i - 10, PageDown: (i) => i + 10, Home: () => 0, End: () => count - 1,
    }
    const move = moves[e.key]
    if (move && count > 1) {
      e.preventDefault()
      go(move)
    } else if (e.key === '+' || e.key === '=') zoomBy(1.25)
    else if (e.key === '-') zoomBy(0.8)
    else if (e.key === '0') fit()
  }

  function onDown(e: PointerEvent<HTMLDivElement>) {
    if (e.button !== 0) return
    drag.current = { x: e.clientX, y: e.clientY, pan, steps: 0 }
    e.currentTarget.setPointerCapture?.(e.pointerId)
  }
  function onMove(e: PointerEvent) {
    const d = drag.current
    if (!d) return
    if (zoom > 1) return setPan([d.pan[0] + e.clientX - d.x, d.pan[1] + e.clientY - d.y])
    if (e.pointerType === 'mouse' || count < 2) return
    const steps = Math.trunc((e.clientY - d.y) / TOUCH_STEP)
    const by = steps - d.steps
    if (by === 0) return
    d.steps = steps
    go((i) => i + by)
  }
  const onUp = () => {
    drag.current = null
  }

  const toggleFull = () => void (full ? document.exitFullscreen?.() : wrap.current?.requestFullscreen?.())?.catch?.(() => undefined)

  return (
    <div ref={wrap} className={cn('flex min-w-0 flex-col gap-[10px]', full && 'bg-sh-card p-[16px]')}>
      <div
        ref={frame}
        role="group"
        tabIndex={0}
        aria-label={label}
        onKeyDown={onKey}
        onPointerDown={onDown}
        onPointerMove={onMove}
        onPointerUp={onUp}
        onPointerCancel={onUp}
        className={cn(
          'relative flex select-none items-center justify-center overflow-hidden rounded-[16px] bg-black outline-offset-2 focus-visible:outline-2 focus-visible:outline-sh-accent',
          full ? 'min-h-0 flex-1' : height,
          zoom > 1 && 'cursor-grab active:cursor-grabbing',
        )}
        style={{ touchAction: count > 1 || zoom > 1 ? 'none' : 'auto' }}
      >
        <div className="flex size-full items-center justify-center" style={{ transform: `translate(${pan[0]}px, ${pan[1]}px) scale(${zoom})` }}>
          {children}
        </div>
        {overlay}
      </div>
      {count > 1 && (
        <label className="flex min-h-[28px] items-center gap-[10px] text-[13px] tabular-nums text-sh-text-2">
          <span className="shrink-0">
            {unit} {index + 1} of {count}
          </span>
          <input
            type="range"
            min={1}
            max={count}
            value={index + 1}
            onChange={(e) => go(() => Number(e.target.value) - 1)}
            className="min-w-0 flex-1 accent-[var(--accent)]"
          />
        </label>
      )}
      <div className="flex flex-wrap items-center gap-x-[12px] gap-y-[8px]">
        {controls}
        <span className="ml-auto flex items-center gap-[4px]">
          <RoundButton icon={ZoomOut} size={36} iconSize={16} variant="control" label="Zoom out" disabled={zoom <= MIN_ZOOM} onClick={() => zoomBy(0.8)} />
          <RoundButton icon={ZoomIn} size={36} iconSize={16} variant="control" label="Zoom in" disabled={zoom >= MAX_ZOOM} onClick={() => zoomBy(1.25)} />
          <RoundButton icon={RotateCcw} size={36} iconSize={16} variant="control" label="Fit the picture" disabled={zoom === 1} onClick={fit} />
          <RoundButton icon={full ? Minimize2 : Maximize2} size={36} iconSize={16} variant="control" label={full ? 'Leave full screen' : 'Full screen'} onClick={toggleFull} />
        </span>
      </div>
      {note}
    </div>
  )
}
