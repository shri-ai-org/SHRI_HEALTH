import { CalendarDays, ChevronDown, ChevronRight, FlaskConical, HeartPulse, Home, LayoutGrid, LogOut, Mail, Menu, Moon, X, type LucideIcon } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { cn } from '../../../design-system/lib/cn'
import { usePortalApi } from '../api/portalApi'
import { useResource } from '../api/useResource'
import { ClinicZone } from '../clinicZone'
import { pathEnabled, portalMessagesOn } from '../features'
import { Link, useRouter } from '../router'
import { useSession } from '../session'
import { SourceCodeLink } from '../sourceCode'
import { recentResults, repliesWaiting, RECENT_DAYS } from './counts'
import { BrandMark, initialsOf } from './parts'
import { openPastNext } from './pastTab'

/*
 * The redesign's frame. A top bar across the page (the logo and "Shri-AI Health" together, and a
 * user menu with the patient's name), a slim 72px labelled rail on the left from 768px, and a
 * bottom tab bar with a "More" sheet on phones. Every route stays reachable: Health and More open
 * flyouts from the rail; on phones they sit in the More sheet with the account items. Video visit
 * isn't a menu entry: it's joined from Home and from the appointment rows and details.
 */

type Item = { to: string; label: string; onSelect?: () => void }

const under = (path: string, prefix: string) => path === prefix || path.startsWith(`${prefix}/`)

/** Messages as threads (real API); without the switch, the old Inbox, Sent and Trash folders. */
const THREADS = portalMessagesOn()
const FOLDERS = pathEnabled('/messages') && !THREADS
const MESSAGES_TO = FOLDERS ? '/messages/inbox' : '/messages'

const HEALTH: Item[] = [
  { to: '/health-issues', label: 'Health issues' },
  { to: '/allergies', label: 'Allergies' },
  { to: '/prescriptions', label: 'Medications' },
  { to: '/health-trends', label: 'Health trends' },
  { to: '/immunizations', label: 'Immunizations' },
].filter((i) => pathEnabled(i.to))

/** Visit summaries have no list of their own: each past visit links its summary. */
const VISIT_SUMMARIES: Item | null = pathEnabled('/visit-summaries') && pathEnabled('/appointments') ? { to: '/appointments', label: 'Visit summaries', onSelect: openPastNext } : null
const HEALTH_MENU: Item[] = [...HEALTH, ...(VISIT_SUMMARIES ? [VISIT_SUMMARIES] : [])]

const MORE: Item[] = [
  { to: '/patient-documents', label: 'Patient documents' },
  { to: '/reports', label: 'Reports' },
  { to: '/document-templates', label: 'Document templates' },
  { to: '/billing', label: 'Billing' },
  { to: '/patient-education', label: 'Patient education' },
  ...(FOLDERS ? [{ to: '/messages/sent', label: 'Sent messages' }, { to: '/messages/trash', label: 'Deleted messages' }] : []),
].filter((i) => pathEnabled(i.to))

const ACCOUNT: Item[] = [
  { to: '/demographics', label: 'Profile' },
  { to: '/e-signature', label: 'E-signature' },
].filter((i) => pathEnabled(i.to))

const CREDITS = pathEnabled('/credits')

type Main = { to: string; label: string; icon: LucideIcon; match: string }
const MAIN: Main[] = [
  { to: '/', label: 'Home', icon: Home, match: '/' },
  ...(pathEnabled('/appointments') ? [{ to: '/appointments', label: 'Visits', icon: CalendarDays, match: '/appointments' }] : []),
  ...(pathEnabled('/test-results') ? [{ to: '/test-results', label: 'Results', icon: FlaskConical, match: '/test-results' }] : []),
  ...(pathEnabled('/messages') ? [{ to: MESSAGES_TO, label: 'Messages', icon: Mail, match: '/messages' }] : []),
]

const isCurrent = (path: string, m: Main) => (m.match === '/' ? path === '/' : under(path, m.match))
const inList = (path: string, items: Item[]) => items.some((i) => under(path, i.to))

/** The counts beside Results and Messages, read once when the portal opens. */
function useNavCounts(): { results: number; replies: number } {
  const api = usePortalApi()
  const results = useResource(() => (pathEnabled('/test-results') ? api.listLabResults() : Promise.resolve([])), [])
  const threads = useResource(() => (pathEnabled('/messages') && THREADS ? api.listMessageThreads() : Promise.resolve([])), [])
  // The folders' inbox has a real unread flag (as the old menu counted it).
  const inbox = useResource(() => (FOLDERS ? api.listMessages('inbox') : Promise.resolve(null)), [])
  const [now] = useState(() => new Date())
  const unread = inbox.status === 'ready' && inbox.data ? inbox.data.items.filter((m) => !m.read).length : 0
  return {
    results: results.status === 'ready' ? recentResults(results.data, now).length : 0,
    replies: FOLDERS ? unread : threads.status === 'ready' ? repliesWaiting(threads.data).length : 0,
  }
}

function countLabel(to: string, n: number): string {
  if (to === '/test-results') return `${n} in the last ${RECENT_DAYS} days`
  if (FOLDERS) return `${n} unread`
  return n === 1 ? '1 reply waiting' : `${n} replies waiting`
}

/** Dark theme: the same switch the rest of the app reads at start (`shri-theme`). */
function useDarkTheme(): [boolean, () => void] {
  const [dark, setDark] = useState(() => document.documentElement.classList.contains('dark'))
  const toggle = () => {
    const next = !dark
    document.documentElement.classList.toggle('dark', next)
    try {
      localStorage.setItem('shri-theme', next ? 'dark' : 'light')
    } catch {
      // Storage can be blocked; the theme still changes for this visit.
    }
    setDark(next)
  }
  return [dark, toggle]
}

/** One container for the top bar, the page and the footer: shared left and right edges. */
const CONTAINER = 'mx-auto w-full max-w-[96rem] px-4 sm:px-6 lg:px-10'

type Open = 'none' | 'health' | 'more' | 'user' | 'sheet'

export function RedesignShell({ children }: { children: ReactNode }) {
  const { path } = useRouter()
  const { session, signOut } = useSession()
  const counts = useNavCounts()
  const countFor = (to: string) => (to === '/test-results' ? counts.results : under(to, '/messages') ? counts.replies : 0)
  const [open, setOpen] = useState<Open>('none')
  const [openPath, setOpenPath] = useState(path)
  if (openPath !== path) {
    setOpenPath(path)
    setOpen('none')
  }
  const toggle = (o: Open) => setOpen((cur) => (cur === o ? 'none' : o))
  const close = () => setOpen('none')
  const name = session.patient.displayName
  const [dark, toggleDark] = useDarkTheme()
  const doSignOut = () => signOut('signed-out')

  return (
    <div className="rd-shell portal flex min-h-dvh flex-col">
      <a href="#main" className="sr-only z-50 rounded-lg bg-(--rd-card) px-4 py-3 font-semibold text-(--rd-current-ink) focus:not-sr-only focus:fixed focus:top-2 focus:left-2">
        Skip to main content
      </a>

      <header className="sticky top-0 z-40 h-16 border-b border-(--rd-line) bg-(--rd-card) md:pl-[72px]">
        {/* The same container as the page, so the logo and the menu line up with the content's edges. */}
        <div className={cn(CONTAINER, 'flex h-full items-center gap-3')}>
          <Brand />
          <div className="ml-auto hidden md:block">
            <UserMenu name={name} open={open === 'user'} onToggle={() => toggle('user')} onClose={close} path={path} dark={dark} onDark={toggleDark} onSignOut={doSignOut} />
          </div>
          <span aria-hidden="true" className="ml-auto flex size-10 items-center justify-center rounded-full bg-(--rd-current-bg) text-sm font-semibold text-(--rd-current-ink) md:hidden" title={name}>
            {initialsOf(name)}
          </span>
        </div>
      </header>

      <div className="flex min-w-0 flex-1">
        <nav aria-label="Main" className="fixed top-16 bottom-0 left-0 z-30 hidden w-[72px] border-r border-(--rd-line) bg-(--rd-card) md:block">
          <ul className="flex flex-col gap-1 pt-3">
            {MAIN.map((m) => (
              <li key={m.to}>
                <RailLink item={m} current={isCurrent(path, m)} count={countFor(m.to)} />
              </li>
            ))}
            {HEALTH_MENU.length ? (
              <li className="relative">
                <RailButton icon={HeartPulse} label="Health" open={open === 'health'} current={inList(path, HEALTH)} controls="health-flyout" onClick={() => toggle('health')} />
                {open === 'health' ? <Flyout id="health-flyout" title="Health" items={HEALTH_MENU} path={path} onClose={close} /> : null}
              </li>
            ) : null}
            {MORE.length ? (
              <li className="relative">
                <RailButton icon={LayoutGrid} label="More" open={open === 'more'} current={inList(path, MORE)} controls="more-flyout" onClick={() => toggle('more')} />
                {open === 'more' ? <Flyout id="more-flyout" title="More" items={MORE} path={path} onClose={close} /> : null}
              </li>
            ) : null}
          </ul>
        </nav>

        <div className="flex min-w-0 flex-1 flex-col md:pl-[72px]">
          <main id="main" tabIndex={-1} className="rd-main w-full flex-1 outline-none">
            <div className={cn(CONTAINER, 'pt-6 pb-28 [--rd-top-gap:1.5rem] md:pb-12 lg:pt-8 lg:[--rd-top-gap:2rem]')}>
              <ClinicZone>{children}</ClinicZone>
            </div>
          </main>

          <footer className={cn(CONTAINER, 'mb-20 pb-4 text-sm text-(--rd-muted) md:mb-0')}>
            <p className="border-t border-(--rd-line) pt-3">
              <strong className="font-semibold text-(--rd-rose-ink)">For a medical emergency, call 911.</strong>
              {pathEnabled('/messages') ? ' Messages are not for urgent needs.' : ''}{' '}
              <SourceCodeLink className="inline-flex min-h-11 items-center underline underline-offset-2" />
            </p>
          </footer>
        </div>
      </div>

      <TabBar path={path} countFor={countFor} sheetOpen={open === 'sheet'} onMore={() => toggle('sheet')} />
      {open === 'sheet' ? <MoreSheet name={name} path={path} onClose={close} dark={dark} onDark={toggleDark} onSignOut={doSignOut} /> : null}
    </div>
  )
}

/** The logo and "Shri-AI Health" together, as one link home. */
function Brand() {
  return (
    <Link to="/" className="flex min-h-11 min-w-0 items-center gap-2.5 rounded-lg" aria-label="Shri-AI Health patient portal, home">
      <BrandMark />
      <span aria-hidden="true" className="flex min-w-0 flex-col leading-tight">
        <span className="font-semibold tracking-tight whitespace-nowrap text-(--rd-ink)">Shri-AI Health</span>
        <span className="hidden text-sm whitespace-nowrap text-(--rd-muted) sm:block">Patient portal</span>
      </span>
    </Link>
  )
}

function Badge({ n, to }: { n: number; to: string }) {
  if (n <= 0) return null
  return (
    <span className="absolute top-1.5 left-[calc(50%+0.375rem)] inline-flex h-5 min-w-5 items-center justify-center rounded-full bg-(--rd-rose-ink) px-1 text-[0.8125rem] leading-none font-semibold text-(--rd-badge-ink) tabular-nums">
      {n}
      <span className="sr-only">, {countLabel(to, n)}</span>
    </span>
  )
}

const railItem = 'rd-rail-item relative flex min-h-[3.75rem] w-full flex-col items-center justify-center gap-1 px-1 text-[0.8125rem] leading-tight'

function RailLink({ item, current, count }: { item: Main; current: boolean; count: number }) {
  const Icon = item.icon
  return (
    <Link to={item.to} {...(current ? { 'aria-current': 'page' as const } : {})} className={cn(railItem, current ? 'font-semibold text-(--rd-current-ink)' : 'font-medium text-(--rd-muted) hover:text-(--rd-ink)')}>
      <Icon aria-hidden="true" size={22} strokeWidth={current ? 2.25 : 1.75} />
      {item.label}
      <Badge n={count} to={item.to} />
    </Link>
  )
}

function RailButton({ icon: Icon, label, open, current, controls, onClick }: { icon: LucideIcon; label: string; open: boolean; current: boolean; controls: string; onClick: () => void }) {
  return (
    <button
      type="button"
      aria-expanded={open}
      aria-controls={controls}
      data-open={open || current ? 'true' : 'false'}
      onClick={onClick}
      className={cn(railItem, open || current ? 'font-semibold text-(--rd-current-ink)' : 'font-medium text-(--rd-muted) hover:text-(--rd-ink)')}
    >
      <Icon aria-hidden="true" size={22} strokeWidth={open || current ? 2.25 : 1.75} />
      {label}
      {current ? <span className="sr-only">, current section</span> : null}
    </button>
  )
}

/** Closes on Esc and on a click outside; focus moves into it when it opens. */
function useDismiss(onClose: () => void) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    ref.current?.querySelector<HTMLElement>('a, button')?.focus()
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    const onDown = (e: PointerEvent) => {
      const box = ref.current
      if (box && !box.contains(e.target as Node) && !(e.target as HTMLElement).closest?.('[aria-expanded]')) onClose()
    }
    document.addEventListener('keydown', onKey)
    document.addEventListener('pointerdown', onDown)
    return () => {
      document.removeEventListener('keydown', onKey)
      document.removeEventListener('pointerdown', onDown)
    }
  }, [onClose])
  return ref
}

function Flyout({ id, title, items, path, onClose }: { id: string; title: string; items: Item[]; path: string; onClose: () => void }) {
  const ref = useDismiss(onClose)
  return (
    <div ref={ref} id={id} role="region" aria-label={title} className="rd-float absolute top-0 left-[calc(100%+0.5rem)] z-40 w-64 rounded-2xl border border-(--rd-line) bg-(--rd-card) p-2">
      <p className="px-3 pt-2 pb-1 text-sm font-semibold text-(--rd-muted)">{title}</p>
      <ul>
        {items.map((i) => (
          <li key={i.label}>
            <MenuLink item={i} current={!i.onSelect && under(path, i.to)} onPick={onClose} />
          </li>
        ))}
      </ul>
    </div>
  )
}

/** Picking any menu entry closes its menu, also when the page is already open (no path change). */
function MenuLink({ item, current, onPick }: { item: Item; current: boolean; onPick?: () => void }) {
  return (
    <Link
      to={item.to}
      onClick={() => {
        item.onSelect?.()
        onPick?.()
      }}
      {...(current ? { 'aria-current': 'page' as const } : {})}
      className={cn('flex min-h-12 items-center justify-between gap-2 rounded-xl px-3', current ? 'bg-(--rd-current-bg) font-semibold text-(--rd-current-ink)' : 'text-(--rd-ink) hover:bg-(--rd-hover)')}
    >
      {item.label}
      <ChevronRight aria-hidden="true" size={16} className="shrink-0 text-(--rd-muted)" />
    </Link>
  )
}

function ThemeSwitch({ dark, onDark }: { dark: boolean; onDark: () => void }) {
  return (
    <button type="button" role="switch" aria-checked={dark} onClick={onDark} className="flex min-h-12 w-full items-center gap-3 rounded-xl px-3 text-left text-(--rd-ink) hover:bg-(--rd-hover)">
      <Moon aria-hidden="true" size={18} className="text-(--rd-muted)" />
      <span className="flex-1">Dark theme</span>
      <span aria-hidden="true" className={cn('relative h-6 w-10 rounded-full transition-colors', dark ? 'bg-(--rd-brand)' : 'bg-(--rd-field-line)')}>
        <span className={cn('absolute top-0.5 size-5 rounded-full bg-white transition-[left]', dark ? 'left-[1.125rem]' : 'left-0.5')} />
      </span>
    </button>
  )
}

/** Account items shared by the desktop user menu and the phone More sheet. */
function AccountItems({ path, dark, onDark, onSignOut, onClose }: { path: string; dark: boolean; onDark: () => void; onSignOut: () => void; onClose: () => void }) {
  const api = usePortalApi()
  return (
    <ul>
      {ACCOUNT.map((a) => (
        <li key={a.to}>
          <MenuLink item={a} current={under(path, a.to)} onPick={onClose} />
        </li>
      ))}
      {pathEnabled('/demographics') ? (
        <li>
          <Link to="/demographics" className="flex min-h-12 flex-col justify-center rounded-xl px-3 py-1.5 text-(--rd-ink) hover:bg-(--rd-hover)">
            Language
            <span className="text-sm text-(--rd-muted)">Set your preferred language in your profile</span>
          </Link>
        </li>
      ) : null}
      <li>
        <ThemeSwitch dark={dark} onDark={onDark} />
      </li>
      <li>
        <a href={api.accountSecurityUrl} className="flex min-h-12 items-center rounded-xl px-3 text-(--rd-ink) hover:bg-(--rd-hover)">
          Password and security
        </a>
      </li>
      {CREDITS ? (
        <li>
          <MenuLink item={{ to: '/credits', label: 'Credits' }} current={under(path, '/credits')} onPick={onClose} />
        </li>
      ) : null}
      <li>
        <SourceCodeLink className="flex min-h-12 items-center rounded-xl px-3 text-(--rd-ink) hover:bg-(--rd-hover)" />
      </li>
      <li className="mt-1 border-t border-(--rd-line) pt-1">
        <button type="button" onClick={onSignOut} className="flex min-h-12 w-full items-center gap-3 rounded-xl px-3 text-(--rd-ink) hover:bg-(--rd-hover)">
          <LogOut aria-hidden="true" size={18} className="text-(--rd-muted)" /> Sign out
        </button>
      </li>
    </ul>
  )
}

function UserMenu({ name, open, onToggle, onClose, path, dark, onDark, onSignOut }: { name: string; open: boolean; onToggle: () => void; onClose: () => void; path: string; dark: boolean; onDark: () => void; onSignOut: () => void }) {
  return (
    <div className="relative">
      <button type="button" aria-expanded={open} aria-controls="user-menu" onClick={onToggle} className="flex min-h-11 max-w-[18rem] items-center gap-2.5 rounded-full py-1 pr-3 pl-1 hover:bg-(--rd-hover)">
        <span aria-hidden="true" className="flex size-9 shrink-0 items-center justify-center rounded-full bg-(--rd-current-bg) text-sm font-semibold text-(--rd-current-ink)">
          {initialsOf(name)}
        </span>
        <span className="truncate font-medium text-(--rd-ink)" title={name}>
          {name}
        </span>
        <ChevronDown aria-hidden="true" size={16} className="shrink-0 text-(--rd-muted)" />
        <span className="sr-only">, account menu</span>
      </button>
      {open ? <UserPanel name={name} path={path} onClose={onClose} dark={dark} onDark={onDark} onSignOut={onSignOut} /> : null}
    </div>
  )
}

function UserPanel({ name, path, onClose, dark, onDark, onSignOut }: { name: string; path: string; onClose: () => void; dark: boolean; onDark: () => void; onSignOut: () => void }) {
  const ref = useDismiss(onClose)
  return (
    <div ref={ref} id="user-menu" role="region" aria-label="Account" className="rd-float absolute top-[calc(100%+0.5rem)] right-0 z-50 w-72 rounded-2xl border border-(--rd-line) bg-(--rd-card) p-2">
      <p className="truncate px-3 pt-2 pb-2 font-semibold text-(--rd-ink)" title={name}>
        {name}
      </p>
      <AccountItems path={path} dark={dark} onDark={onDark} onSignOut={onSignOut} onClose={onClose} />
    </div>
  )
}

/** Phones: Home, Visits, Results, Messages and More, at the bottom. */
function TabBar({ path, countFor, sheetOpen, onMore }: { path: string; countFor: (to: string) => number; sheetOpen: boolean; onMore: () => void }) {
  const onTab = MAIN.some((m) => isCurrent(path, m))
  return (
    <nav aria-label="Main" className="fixed inset-x-0 bottom-0 z-40 border-t border-(--rd-line) bg-(--rd-card) pb-[env(safe-area-inset-bottom)] md:hidden">
      <ul className="grid" style={{ gridTemplateColumns: `repeat(${MAIN.length + 1}, minmax(0, 1fr))` }}>
        {MAIN.map((m) => {
          const current = isCurrent(path, m)
          const Icon = m.icon
          return (
            <li key={m.to}>
              <Link to={m.to} {...(current ? { 'aria-current': 'page' as const } : {})} className={cn('rd-tab-item relative flex min-h-16 flex-col items-center justify-center gap-0.5 text-[0.8125rem]', current ? 'font-semibold text-(--rd-current-ink)' : 'font-medium text-(--rd-muted)')}>
                <Icon aria-hidden="true" size={22} strokeWidth={current ? 2.25 : 1.75} />
                {m.label}
                <Badge n={countFor(m.to)} to={m.to} />
              </Link>
            </li>
          )
        })}
        <li>
          <button
            type="button"
            aria-expanded={sheetOpen}
            aria-controls="more-sheet"
            onClick={onMore}
            className={cn('flex min-h-16 w-full flex-col items-center justify-center gap-0.5 text-[0.8125rem]', sheetOpen || !onTab ? 'font-semibold text-(--rd-current-ink)' : 'font-medium text-(--rd-muted)')}
          >
            {sheetOpen ? <X aria-hidden="true" size={22} /> : <Menu aria-hidden="true" size={22} />}
            More
          </button>
        </li>
      </ul>
    </nav>
  )
}

/** Everything else on phones, as a sheet above the tab bar; Esc or a tap outside closes it. */
function MoreSheet({ name, path, onClose, dark, onDark, onSignOut }: { name: string; path: string; onClose: () => void; dark: boolean; onDark: () => void; onSignOut: () => void }) {
  const ref = useDismiss(onClose)
  return (
    <div className="fixed inset-x-0 top-16 bottom-16 z-30 md:hidden">
      <div aria-hidden="true" className="absolute inset-0 bg-scrim" onClick={onClose} />
      <div ref={ref} id="more-sheet" role="dialog" aria-label="More" className="rd-float absolute inset-x-0 bottom-0 max-h-full overflow-y-auto rounded-t-3xl border-t border-(--rd-line) bg-(--rd-card) px-3 pt-3 pb-4">
        <SheetGroup title="Health" items={HEALTH_MENU} path={path} onClose={onClose} />
        <SheetGroup title="More" items={MORE} path={path} onClose={onClose} />
        <p className="truncate px-3 pt-4 pb-1 text-sm font-semibold text-(--rd-muted)" title={name}>
          {name}
        </p>
        <AccountItems path={path} dark={dark} onDark={onDark} onSignOut={onSignOut} onClose={onClose} />
      </div>
    </div>
  )
}

function SheetGroup({ title, items, path, onClose }: { title: string; items: Item[]; path: string; onClose: () => void }) {
  if (!items.length) return null
  return (
    <>
      <p className="px-3 pt-2 pb-1 text-sm font-semibold text-(--rd-muted)">{title}</p>
      <ul className="mb-1">
        {items.map((i) => (
          <li key={i.label}>
            <MenuLink item={i} current={!i.onSelect && under(path, i.to)} onPick={onClose} />
          </li>
        ))}
      </ul>
    </>
  )
}
