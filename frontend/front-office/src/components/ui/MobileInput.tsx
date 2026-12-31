import { useLayoutEffect, useRef, type ClipboardEvent, type ComponentPropsWithoutRef } from 'react'
import { editPhone, formatPhoneDigits, isForeignPhone, phoneDigits } from '../../../../src/lib/usInputFormat'

/** The one mobile-number field. Shows (617) 555-0188 while it is typed (Vimal, 28 Dec): digits
 *  only, at most 10, a leading 1 or +1 dropped, and backspace goes over the brackets and the space.
 *  A paste of "+1 617-555-0188" or "617.555.0188" fills it the same way. `value` and
 *  `onValueChange` stay the 10 national digits, so every form sends what it sent before. It renders
 *  the caller's own input styling, so existing forms look exactly as before. */
export function MobileInput({
  value,
  onValueChange,
  ...props
}: Omit<ComponentPropsWithoutRef<'input'>, 'value' | 'onChange' | 'type' | 'maxLength'> & {
  value: string
  onValueChange: (value: string) => void
}) {
  const text = formatPhoneDigits(value)
  const input = useRef<HTMLInputElement>(null)
  // Where the cursor goes after the next render; React's new value would otherwise put it at the end.
  const caret = useRef<number | null>(null)
  useLayoutEffect(() => {
    if (caret.current !== null && input.current === document.activeElement) input.current?.setSelectionRange(caret.current, caret.current)
    caret.current = null
  })

  function apply(next: { caret: number; digits: string }) {
    caret.current = next.caret
    onValueChange(next.digits)
  }

  function handlePaste(event: ClipboardEvent<HTMLInputElement>) {
    event.preventDefault()
    const { selectionStart: start, selectionEnd: end } = event.currentTarget
    const pasted = event.clipboardData.getData('text')
    // A whole number replaces what is there; a few digits go in at the cursor.
    if (phoneDigits(pasted).length === 10 || isForeignPhone(pasted)) return apply(editPhone('', pasted, pasted.length))
    const from = start ?? text.length
    apply(editPhone('', text.slice(0, from) + pasted + text.slice(end ?? from), from + pasted.length))
  }

  return (
    <input
      {...props}
      ref={input}
      // Typed, never scanned: the scanner listener leaves fast typing here alone.
      data-no-scan=""
      type="tel"
      inputMode="numeric"
      autoComplete="tel-national"
      placeholder={props.placeholder ?? '(555) 555-0100'}
      maxLength={14}
      value={text}
      onChange={(event) =>
        apply(editPhone(text, event.target.value, event.target.selectionStart ?? event.target.value.length, (event.nativeEvent as InputEvent).inputType))
      }
      onPaste={handlePaste}
    />
  )
}
