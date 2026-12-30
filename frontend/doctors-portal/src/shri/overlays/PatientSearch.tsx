/**
 * §6.3 / GP-03 — patient search. Opens from the rail button or `/`. One kind
 * of result, because a doctor at the search box is looking for a patient:
 * screens are in the nav, and orders and results live on the patient's
 * record. The old palette's rule (`src/shell/OverlayHost.tsx` `SearchPalette`):
 * the first six of the sample-data kit until the doctor types, then everyone
 * whose name or UHID contains the query, eight at most — AI-901 "returns
 * nothing the caller cannot already read". Arrows move the highlight, Enter
 * opens the record.
 */

import { AnimatePresence, motion } from 'framer-motion'
import { ChevronRight, Mic, Search, Square } from 'lucide-react'
import { useId, useState, type KeyboardEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import { PATIENTS, type Patient } from '@/data/kit'
import { historyOffer } from '../../../shri-health/historySearch'
import { usePatientSearch } from '../../../shri-health/search'

import { P } from '../app/paths'
import { cn } from '../lib/cn'
import { initials } from '../lib/initials'
import { useSpokenSearch } from '../logic/spokenSearch'
import { useShri } from '../state/store'
import { HistoryOffer, HistoryPanel, useHistorySearch } from './HistorySearch'
import { useModalFrame } from '../ui/frames'
import { useFocusTrap } from '../ui/hooks'
import { Avatar, Icon, RoundButton } from '../ui/primitives'

const REAL_API = typeof __SHRI_REAL_API__ !== 'undefined' && __SHRI_REAL_API__

export function PatientSearch() {
  const open = useShri((s) => s.searchOpen)
  return <AnimatePresence>{open && <Palette key="search" />}</AnimatePresence>
}

/** Development preview only: the same search, drawn in the page instead of as a modal. */
export function PatientSearchPanel() {
  return <Palette embedded />
}

function Palette({ embedded = false }: { embedded?: boolean }) {
  const close = useShri((s) => s.closeSearch)
  const navigate = useNavigate()
  const ref = useFocusTrap<HTMLDivElement>(!embedded)
  const frame = useModalFrame(560, 'top')
  const listId = useId()
  const [q, setQ] = useState('')
  const [active, setActive] = useState(0)
  // The mic writes the spoken words into the box (the notes' recorder: listens until Stop, pauses when the tab is hidden).
  const voice = useSpokenSearch((spoken) => {
    setQ(spoken)
    setHistory(null)
    setActive(0)
  })

  const typed = q.trim() !== ''
  const { rows, loading, failed, retry } = usePatientSearch(q)
  // Search by history (D125): any text that isn't a name, MRN, phone or date of birth is offered
  // first, and runs only when clicked. A 403 hides the offer for the rest of this search.
  const hs = useHistorySearch()
  const [history, setHistory] = useState<string | null>(null)
  const [historyBlocked, setHistoryBlocked] = useState(false)
  const offer = historyBlocked ? null : historyOffer(q, { on: hs.on(), may: hs.may(), nameMatches: rows.length })
  const lead = offer ? 1 : 0
  const hi = Math.min(active, Math.max(rows.length + lead - 1, 0))
  // The list of names (and the history offer) is shown unless a history search has taken its place.
  const listShown = !history && (rows.length > 0 || Boolean(offer))

  function open(p: Patient) {
    close()
    navigate(P.record(p.id))
  }
  function onKey(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      setActive(Math.min(hi + 1, rows.length + lead - 1))
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setActive(Math.max(hi - 1, 0))
    } else if (e.key === 'Enter' && offer && hi === 0) {
      e.preventDefault()
      setHistory(offer)
    } else if (e.key === 'Enter' && rows[hi - lead]) {
      e.preventDefault()
      open(rows[hi - lead])
    }
  }

  return (
    <div className={embedded ? 'h-full w-full' : cn(frame.outer, 'z-60')} style={embedded ? undefined : frame.outerStyle}>
      <motion.div
        ref={ref}
        role="dialog"
        aria-label="Patient search"
        variants={frame.variants}
        initial="hidden"
        animate="shown"
        exit="exit"
        className={cn('rounded-[24px] bg-sh-card p-[12px] pb-[10px] text-sh-text shadow-sh-modal', embedded ? 'sh-scrollbar h-full overflow-y-auto' : frame.inner)}
      >
        <div className="relative">
          <Icon icon={Search} size={18} className="pointer-events-none absolute left-[18px] top-1/2 -translate-y-1/2 text-sh-text-3" />
          <input
            value={q}
            onChange={(e) => {
              if (voice.listening) voice.stop()
              setQ(e.target.value)
              setHistory(null)
              setActive(0)
            }}
            onKeyDown={onKey}
            data-autofocus="true"
            role="combobox"
            aria-expanded={listShown}
            aria-controls={listShown ? listId : undefined}
            aria-activedescendant={!history && (rows[hi - lead] || (offer && hi === 0)) ? `${listId}-${hi}` : undefined}
            aria-autocomplete="list"
            aria-label="Patient search"
            aria-describedby={history ? undefined : `${listId}-hint`}
            // SHRI_HEALTH: no sample patient as the hint with the API (U.S. market, synthetic data only).
            placeholder={REAL_API ? 'Search patients' : 'R. Lakshmanan · ISH-0044051'}
            autoComplete="off"
            spellCheck={false}
            className={cn('h-[52px] w-full rounded-full bg-sh-control pl-[48px] text-[14px] text-sh-text placeholder:text-sh-muted', voice.available ? 'pr-[60px]' : 'pr-[18px]')}
          />
          {voice.available && (
            <RoundButton
              icon={voice.listening ? Square : Mic}
              size={40}
              variant={voice.listening ? 'accent' : 'ghost'}
              label={voice.listening ? 'Stop dictating the search' : 'Say the patient\'s name or MRN'}
              aria-pressed={voice.listening}
              onClick={voice.toggle}
              className="absolute right-[6px] top-1/2 -translate-y-1/2"
            />
          )}
        </div>
        {voice.notice && voice.available && (
          <p role="status" className="mt-[8px] px-[12px] text-[12px] text-sh-text-2">
            {voice.notice}
          </p>
        )}

        {history ? (
          <HistoryPanel
            text={history}
            onClose={() => setHistory(null)}
            onPicked={close}
            onForbidden={() => {
              setHistoryBlocked(true)
              setHistory(null)
            }}
          />
        ) : (
          <>
          <p id={`${listId}-hint`} className="mt-[10px] px-[12px] text-[12px] text-sh-text-3">
            {REAL_API ? 'Name, MRN, phone or date of birth' : 'Name or UHID'} · type / from anywhere
          </p>
          <p className="mt-[10px] px-[12px] text-[11px] font-semibold uppercase tracking-[0.08em] text-sh-text-3">{typed ? 'Results' : REAL_API ? 'Today and recent' : 'Patients'}</p>

          {failed && !offer ? (
            <p role="alert" className="px-[12px] pb-[8px] pt-[10px] text-[13px] text-sh-warn-fg">
              {typed ? 'The search could not be run.' : "Today's patients could not be loaded."}{' '}
              <button type="button" className="font-semibold underline max-[1023px]:min-h-[44px]" onClick={retry}>Try again</button>
            </p>
          ) : rows.length === 0 && loading && !offer ? (
            <p role="status" className="px-[12px] pb-[8px] pt-[10px] text-[13px] text-sh-text-2">
              {typed ? 'Searching…' : "Loading today's patients…"}
            </p>
          ) : rows.length === 0 && !offer ? (
            <p className="px-[12px] pb-[8px] pt-[10px] text-[13px] text-sh-text-2">
              {REAL_API
                ? typed
                  ? 'Nothing matched. Try the full last name with the first name, or the MRN, phone or date of birth.'
                  : 'No patients today or in the last 31 days. Search by name, MRN, phone or date of birth.'
                : `Nothing matched. Only the ${PATIENTS.length} patients in the sample-data kit exist here — the atlas forbids inventing another.`}
            </p>
          ) : (
            <ul id={listId} role="listbox" aria-label={typed ? 'Results' : 'Patients'} className="mt-[6px] flex flex-col gap-[2px]">
              {offer && <HistoryOffer text={offer} id={`${listId}-0`} selected={hi === 0} onStart={() => setHistory(offer)} />}
              {rows.map((p, i) => (
                <li key={p.id} id={`${listId}-${i + lead}`} role="option" aria-selected={i + lead === hi}>
                  <Link
                    to={P.record(p.id)}
                    onClick={close}
                    onMouseEnter={() => setActive(i + lead)}
                    className={cn(
                      'flex h-[52px] items-center gap-[12px] rounded-[16px] px-[10px] text-sh-text transition-colors duration-150',
                      i + lead === hi ? 'bg-sh-hover-strong' : 'hover:bg-sh-hover',
                    )}
                  >
                    <Avatar initials={initials(p.name)} variant="pend" size={36} />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-[14px] font-medium">{p.name}</span>
                      <span className="block truncate text-[12px] tabular-nums text-sh-text-3">
                        {/* With the API a search result has no bed or place, so nothing is said about one. */}
                        {REAL_API ? `${p.uhid} · ${p.age}/${p.sex}` : `${p.uhid} · ${p.age}/${p.sex} · ${p.bed ?? 'outpatient'}`}
                      </span>
                    </span>
                    <Icon icon={ChevronRight} size={16} className="text-sh-chev" />
                  </Link>
                </li>
              ))}
            </ul>
          )}
          </>
        )}
      </motion.div>
    </div>
  )
}
