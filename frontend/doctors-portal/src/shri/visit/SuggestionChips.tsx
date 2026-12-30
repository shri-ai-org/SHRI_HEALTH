/**
 * AI accept/reject chips for one card (#635 Stage 2, Vimal's cut for Tue 29): each pending suggestion
 * of the card's kind, marked as AI, with Accept (makes a draft only) and Reject (asks for a reason).
 * Nothing shows for other roles, when AI is off (409) or refused (403), or when there is nothing to
 * decide; a failed read says so with Try again.
 */
import { Check, RotateCcw, X } from 'lucide-react'
import { Component, Suspense, useState, type ReactNode } from 'react'

import type { AmbientSuggestion, AmbientSuggestionKind } from '../../../../src/api/generated/model'
import { forget } from '../../../shri-health/resource'
import { chipText, decide, maySeeSuggestions, ofKind, readSuggestions, suggestionsKey } from '../../../shri-health/visitSuggestions'
import { AI_NOTICE } from '../ui/AiNotice'
import { RejectDialog } from '../ui/ai'
import { Diamond, Icon } from '../ui/primitives'

const btn = 'inline-flex min-h-[32px] items-center gap-[4px] rounded-full px-[10px] text-[12px] font-semibold max-[1023px]:min-h-[44px] disabled:opacity-60'

function Chip({ s, encounterId, onDecided }: { s: AmbientSuggestion; encounterId: string; onDecided: (accepted: boolean) => void }) {
  const [busy, setBusy] = useState(false)
  const [rejecting, setRejecting] = useState(false)
  const [problem, setProblem] = useState('')
  const text = chipText(s)
  const run = async (d: { decision: 'accepted' } | { decision: 'rejected'; reason: string }) => {
    setBusy(true)
    setProblem('')
    try {
      await decide(encounterId, s.id, d)
      onDecided(d.decision === 'accepted')
    } catch {
      setProblem(d.decision === 'accepted' ? 'Not accepted. Try again.' : 'Not rejected. Try again.')
      onDecided(false)
    } finally {
      setBusy(false)
    }
  }
  return (
    <li className="flex flex-col gap-[6px] rounded-[14px] border-l-[3px] border-sh-ai bg-sh-accent-soft px-[12px] py-[8px] text-[13px] text-sh-text">
      <span className="inline-flex items-center gap-[6px] text-[12px] font-semibold text-sh-accent-ink">
        <Diamond title="AI suggestion" className="text-[12px]/none text-sh-accent-ink" />{AI_NOTICE} Accept adds it as a draft.
      </span>
      <span className="break-words">{text}</span>
      <span className="flex flex-wrap gap-[6px]">
        <button type="button" disabled={busy} aria-label={`Accept ${text} as a draft`} className={`${btn} bg-sh-accent text-sh-accent-ink`} onClick={() => run({ decision: 'accepted' })}>
          <Icon icon={Check} size={13} />Accept
        </button>
        <button type="button" disabled={busy} aria-label={`Reject ${text}`} className={`${btn} bg-sh-card text-sh-text`} onClick={() => setRejecting(true)}>
          <Icon icon={X} size={13} />Reject
        </button>
      </span>
      {problem && <span role="alert" className="w-full text-[12px] text-sh-warn-fg">{problem}</span>}
      <RejectDialog open={rejecting} capabilityName={text} onCancel={() => setRejecting(false)}
        onConfirm={(reason, more) => { setRejecting(false); void run({ decision: 'rejected', reason: more?.trim() ? `${reason}: ${more.trim()}` : reason }) }} />
    </li>
  )
}

function Chips({ encounterId, kind, onAccepted }: { encounterId: string; kind: AmbientSuggestionKind; onAccepted: () => void }) {
  const [, setTick] = useState(0)
  const items = ofKind(readSuggestions(encounterId), kind)
  if (items.length === 0) return null
  return (
    <ul aria-label="AI suggestions" className="mb-[10px] flex flex-col gap-[6px]">
      {items.map((s) => (
        <Chip key={s.id} s={s} encounterId={encounterId} onDecided={(accepted) => { if (accepted) onAccepted(); setTick((t) => t + 1) }} />
      ))}
    </ul>
  )
}

class ReadFailed extends Component<{ encounterId: string; children: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() {
    return { failed: true }
  }
  render() {
    if (!this.state.failed) return this.props.children
    return (
      <p role="alert" className="mb-[10px] text-[13px] text-sh-warn-fg">
        AI suggestions could not be loaded.{' '}
        <button type="button" className="inline-flex items-center gap-[4px] font-semibold underline max-[1023px]:min-h-[44px]" onClick={() => { forget(suggestionsKey(this.props.encounterId)); this.setState({ failed: false }) }}>
          <Icon icon={RotateCcw} size={12} />Try again
        </button>
      </p>
    )
  }
}

/** The chips of one kind; `onAccepted` lets the card read its drafts again. */
export function SuggestionChips({ encounterId, kind, onAccepted }: { encounterId: string; kind: AmbientSuggestionKind; onAccepted: () => void }) {
  if (!maySeeSuggestions()) return null
  return (
    <ReadFailed encounterId={encounterId}>
      <Suspense fallback={null}><Chips encounterId={encounterId} kind={kind} onAccepted={onAccepted} /></Suspense>
    </ReadFailed>
  )
}
