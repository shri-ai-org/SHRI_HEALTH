import { useState } from 'react'
import type { LucideIcon } from 'lucide-react'
import { NavLink } from 'react-router-dom'
import { ChartLine, ClipboardList, LayoutDashboard, PanelLeftClose, PanelLeftOpen, ShieldCheck, Users, Wallet } from 'lucide-react'
import { navGroupsFor } from './navigation'
import { useNavBadges } from '../../hooks/useNavBadges'
import { cn } from '../../utils/cn'
import { useAdminAccess } from '../../../shri-health/admin/access'
import { useMayRoom } from '../../../shri-health/rooming'

/** One line-icon set (Lucide, already used across the app), one size and stroke, per destination. */
const ICONS: Record<string, LucideIcon> = {
  '/': LayoutDashboard,
  '/patients': Users,
  '/billing': Wallet,
  '/activity-analytics': ChartLine,
  '/admin': ShieldCheck,
}

/**
 * The redesign's navigation from 768 px up (VITE_FEATURE_FO_REDESIGN), the same for the front
 * desk and the medical assistant: a floating navy capsule (80 px, fully rounded, as tall as its
 * items; the brand sits in the header) 12 px from the left, collapsed by default. The destinations are each role's existing ones
 * (navGroupsFor), so every route and permission is unchanged; for the roles that room, Dashboard
 * opens their queue, so it shows a clipboard. Each item is a 44 px circle with its name as the
 * accessible name and as a tooltip (with its count, e.g. "Patients, 7 waiting") on hover and
 * keyboard focus. The current item is a lavender
 * circle with the navy icon (9.0:1); icons are #E7EBF2 on #17263B (12.8:1). The expand toggle
 * shows the names and is forgotten on reload. Below 768 px the phone row takes over.
 */
export function NavRail() {
  const [expanded, setExpanded] = useState(false)
  const badges = useNavBadges()
  const { isAdmin } = useAdminAccess()
  const rooms = useMayRoom()
  const items = navGroupsFor(isAdmin).flatMap((group) => group.items)
  const toggle = expanded ? 'Collapse navigation' : 'Expand navigation'
  const iconFor = (path: string, fallback: LucideIcon) => (path === '/' && rooms ? ClipboardList : (ICONS[path] ?? fallback))

  return (
    <aside
      className={cn(
        // Content height; its first item's centre meets the header row's (44 px down). The shell
        // does not scroll, so it stays in view.
        'z-40 mb-4 ml-3 mr-1 mt-[10px] hidden shrink-0 flex-col self-start rounded-[40px] bg-[var(--fo-rail)] py-3 text-[var(--fo-rail-ink)] md:flex print:hidden',
        expanded ? 'w-56 items-stretch px-3' : 'w-[80px] items-center',
      )}
    >
      <nav aria-label="Main navigation">
        <ul className={cn('flex flex-col gap-3', expanded ? '' : 'items-center')}>
          {items.map(({ path, label, icon, end }) => {
            const Icon = iconFor(path, icon)
            const badge = badges[path]
            const name = badge ? `${label}, ${badge.label}` : label
            return (
              <li key={path}>
                <NavLink
                  to={path}
                  end={end}
                  aria-label={expanded ? undefined : name}
                  className={({ isActive }) =>
                    cn(
                      'group relative flex h-11 items-center gap-3 rounded-full transition-colors duration-150 motion-reduce:transition-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--fo-rail-ink)]',
                      expanded ? 'px-3' : 'w-11 justify-center',
                      isActive ? 'bg-[var(--fo-rail-active)] font-semibold text-[var(--fo-rail)]' : 'hover:bg-white/10',
                    )
                  }
                >
                  {({ isActive }) => (
                    <>
                      <Icon size={21} strokeWidth={1.75} aria-hidden="true" className="shrink-0" />
                      {expanded ? <span className="min-w-0 flex-1 truncate text-sm">{label}</span> : null}
                      {badge ? (
                        <span
                          aria-hidden="true"
                          className={cn(
                            'flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-[var(--fo-rail-active)] px-1 text-[11px] font-bold tabular-nums text-[var(--fo-rail)] ring-2 ring-[var(--fo-rail)]',
                            expanded ? '' : 'absolute -right-1.5 -top-1.5',
                          )}
                        >
                          {badge.count}
                        </span>
                      ) : null}
                      {expanded && badge ? <span className="sr-only">, {badge.label}</span> : null}
                      {isActive ? <span className="sr-only">(current page)</span> : null}
                      {/* The name as a tooltip on hover and on keyboard focus while collapsed. */}
                      {expanded ? null : (
                        <span
                          aria-hidden="true"
                          className="pointer-events-none absolute left-full z-50 ml-4 whitespace-nowrap rounded-md bg-[var(--fo-ink)] px-2.5 py-1.5 text-xs font-medium text-white opacity-0 shadow-[var(--fo-menu-shadow)] transition-opacity duration-150 motion-reduce:transition-none group-hover:opacity-100 group-focus-visible:opacity-100"
                        >
                          {name}
                        </span>
                      )}
                    </>
                  )}
                </NavLink>
              </li>
            )
          })}
        </ul>
      </nav>

      <button
        type="button"
        onClick={() => setExpanded((e) => !e)}
        aria-expanded={expanded}
        aria-label={toggle}
        title={toggle}
        className={cn(
          // Outlined so it reads as a control on the navy.
          'mt-3 flex h-11 items-center gap-3 rounded-full border border-white/40 bg-white/10 text-[var(--fo-rail-ink)] transition-colors duration-150 motion-reduce:transition-none hover:bg-white/20 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--fo-rail-ink)]',
          expanded ? 'px-3' : 'w-11 justify-center',
        )}
      >
        {expanded ? <PanelLeftClose size={21} strokeWidth={1.75} aria-hidden="true" /> : <PanelLeftOpen size={21} strokeWidth={1.75} aria-hidden="true" />}
        {expanded ? <span className="text-sm">Collapse</span> : null}
      </button>
    </aside>
  )
}
