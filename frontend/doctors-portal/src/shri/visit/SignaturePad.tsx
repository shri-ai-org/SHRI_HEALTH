/**
 * A signature drawn with a finger, a pen or the mouse (#635 W9). The doctors' portal's own piece
 * (sh- tokens). Reports the canvas once there is ink, null after Clear; the ink stays as drawn.
 */
import { Eraser } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import { Pill } from '../ui/primitives'

export function SignaturePad({ label, onChange, disabled }: { label: string; onChange: (canvas: HTMLCanvasElement | null) => void; disabled?: boolean }) {
  const ref = useRef<HTMLCanvasElement>(null)
  const drawing = useRef(false)
  const [inked, setInked] = useState(false)

  useEffect(() => {
    const c = ref.current
    if (!c) return
    // Sharp on high-density screens: the bitmap matches the drawn size.
    const r = c.getBoundingClientRect()
    c.width = Math.max(1, Math.round(r.width * 2))
    c.height = Math.max(1, Math.round(r.height * 2))
  }, [])

  const point = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const c = ref.current!
    const r = c.getBoundingClientRect()
    return [((e.clientX - r.left) * c.width) / r.width, ((e.clientY - r.top) * c.height) / r.height] as const
  }
  const ctx = () => {
    const g = ref.current?.getContext('2d')
    if (g) {
      g.lineWidth = 5
      g.lineCap = 'round'
      g.strokeStyle = getComputedStyle(ref.current!).color
    }
    return g
  }

  return (
    <div className="flex flex-col gap-[8px]">
      <canvas
        ref={ref}
        role="img"
        aria-label={inked ? `${label}: signed` : `${label}: not signed yet`}
        className="h-[180px] w-full touch-none rounded-[14px] bg-sh-card text-sh-text inset-ring-2 inset-ring-sh-line-strong aria-disabled:opacity-50"
        aria-disabled={disabled}
        onPointerDown={(e) => {
          if (disabled) return
          const g = ctx()
          if (!g) return
          drawing.current = true
          e.currentTarget.setPointerCapture?.(e.pointerId)
          const [x, y] = point(e)
          g.beginPath()
          g.moveTo(x, y)
        }}
        onPointerMove={(e) => {
          if (!drawing.current) return
          const g = ctx()
          if (!g) return
          const [x, y] = point(e)
          g.lineTo(x, y)
          g.stroke()
          if (!inked) {
            setInked(true)
            onChange(ref.current)
          }
        }}
        onPointerUp={() => {
          drawing.current = false
        }}
      />
      <div className="flex items-center justify-between gap-[8px]">
        <span className="text-[12px] text-sh-text-3">The patient signs in the box.</span>
        <Pill
          variant="control"
          size="xl"
          icon={Eraser}
          disabled={disabled || !inked}
          onClick={() => {
            const c = ref.current
            c?.getContext('2d')?.clearRect(0, 0, c.width, c.height)
            setInked(false)
            onChange(null)
          }}
        >
          Clear
        </Pill>
      </div>
    </div>
  )
}
