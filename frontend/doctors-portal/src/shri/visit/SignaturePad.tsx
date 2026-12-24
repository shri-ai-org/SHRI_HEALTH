/**
 * A signature drawn with a finger, a pen or the mouse (#635 W9). The doctors' portal's own piece
 * (sh- tokens). Reports the canvas once there is ink, null after Clear; the ink stays as drawn.
 * Without a pointer (keyboard, screen reader), the patient's typed full name is written into the
 * same box and counts as the signature, so the signed form is made the same way.
 */
import { Eraser } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'

import { Pill } from '../ui/primitives'

/** `typed`: the signature is the patient's typed name, not drawn (the card then asks for the agreement box). */
export function SignaturePad({ label, onChange, disabled }: { label: string; onChange: (canvas: HTMLCanvasElement | null, typed: boolean) => void; disabled?: boolean }) {
  const ref = useRef<HTMLCanvasElement>(null)
  const drawing = useRef(false)
  const [inked, setInked] = useState(false)
  const [typed, setTyped] = useState('')
  const typedId = useId()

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
  const wipe = () => {
    const c = ref.current
    c?.getContext('2d')?.clearRect(0, 0, c.width, c.height)
  }
  const type = (name: string) => {
    setTyped(name)
    wipe()
    const c = ref.current
    const g = c?.getContext('2d')
    if (!c || !g || name.trim().length < 2) {
      setInked(false)
      onChange(null, false)
      return
    }
    g.font = `italic ${Math.round(c.height * 0.28)}px Georgia, serif`
    g.fillStyle = getComputedStyle(c).color
    g.textBaseline = 'middle'
    g.fillText(name.trim(), c.width * 0.05, c.height * 0.55, c.width * 0.9)
    setInked(true)
    onChange(c, true)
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
          if (typed) type('')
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
            onChange(ref.current, false)
          }
        }}
        onPointerUp={() => {
          drawing.current = false
        }}
      />
      <div className="flex items-center justify-between gap-[8px]">
        <span className="text-[12px] text-sh-text-3">The patient signs in the box, or types their full name below.</span>
        <Pill
          variant="control"
          size="xl"
          icon={Eraser}
          disabled={disabled || !inked}
          onClick={() => {
            wipe()
            setTyped('')
            setInked(false)
            onChange(null, false)
          }}
        >
          Clear
        </Pill>
      </div>
      <label htmlFor={typedId} className="flex flex-col gap-[4px] text-[13px] font-semibold text-sh-text-2">
        Or type the patient's full name to sign
        <input
          id={typedId}
          type="text"
          autoComplete="off"
          maxLength={120}
          value={typed}
          disabled={disabled}
          onChange={(e) => type(e.target.value)}
          className="min-h-[44px] rounded-[10px] bg-sh-control px-[10px] text-[14px] font-normal text-sh-text disabled:opacity-50"
        />
      </label>
    </div>
  )
}
