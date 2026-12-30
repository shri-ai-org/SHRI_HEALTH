import type { Ref } from 'react'
import { useLocation } from 'react-router-dom'
import { UserMenu } from './UserMenu'
import { LanguageSwitcher } from './LanguageSwitcher'
import { ThemeToggle } from './ThemeToggle'
import { LiveClock } from './LiveClock'
import { BrandMark } from './BrandMark'
import { MobileNavRow } from './MobileNavRow'
import { PatientSearch } from '../patient/PatientSearch'
import { readFlow } from '../../flows/flowParams'
import { REAL_API } from '../../../shri-health/client'
import { useSession } from '../../../../src/api/session'

/** Pages with their own patient field: the bar's search steps aside there (as AppBar). */
const OWN_PATIENT_FIELD = new Set(['/services/guest-pass', '/services/mlc', '/services/enquiry'])

/** "Medical Assistant" for a medical assistant, otherwise "Care Entry". */
export function useAppName(): string {
  const { state } = useSession()
  return state.status === 'signed-in' && state.session.user.roles.includes('MA') ? 'Medical Assistant' : 'Care Entry'
}

/**
 * The redesign's global header (VITE_FEATURE_FO_REDESIGN): white and light, beside the navy rail.
 * The brand lockup, the patient search ("/" kept) in the middle, then the date and time, the
 * theme and language controls, and the user menu (avatar, name and role). Below 768 px it carries the brand, then the search and the existing
 * phone row (44 px), since the rail is hidden there.
 */
export function TopNav({ ref }: { ref?: Ref<HTMLElement> }) {
  const { pathname, search } = useLocation()
  const appName = useAppName()
  // Patients has its own search first, so the bar's steps aside there too.
  const showSearch = readFlow(search) === null && !OWN_PATIENT_FIELD.has(pathname) && pathname !== '/patients'

  return (
    <header ref={ref} className="sticky top-0 z-30 shrink-0 border-b border-[var(--fo-hairline)] bg-[var(--fo-white)] print:hidden">
      {/* 72 px: 16 px of top space, then a 56 px row whose centre meets the rail's first item. */}
      <div className="mx-auto flex h-[72px] w-full max-w-[120rem] items-center gap-3 px-4 pt-4 sm:px-6 xl:gap-6 xl:px-8">
        {/* The brand lockup: the mark and the name together, the portal under it. */}
        <a href="https://shri-ai.org" aria-label={`Shri-AI Health ${appName} — shri-ai.org`} className="flex min-h-11 shrink-0 items-center gap-2.5 rounded-md">
          <BrandMark className="h-9" />
          <span className="hidden leading-tight sm:block">
            <span className="block text-base font-bold text-[var(--fo-navy)]">Shri-AI Health</span>
            <span className="block text-xs font-medium text-[var(--fo-muted)]">{appName}</span>
          </span>
        </a>
        {/* The hero of the header, centred: 360 px at 1024, 480 at 1280, 600 from 1440. */}
        <div className="hidden min-w-0 flex-1 justify-center md:flex">
          {showSearch ? (
            <div className="w-[360px] xl:w-[480px] min-[1440px]:w-[600px]">
              <PatientSearch mode="navigate" />
            </div>
          ) : null}
        </div>

        <div className="ml-auto flex min-w-0 shrink-0 items-center gap-1 sm:gap-2 md:ml-0">
          <LiveClock className="max-[359px]:hidden" />
          <ThemeToggle />
          {/* India-only (Indian languages): hidden with the SHRI_HEALTH API. */}
          {REAL_API ? null : (
            <div className="hidden sm:flex">
              <LanguageSwitcher />
            </div>
          )}
          <UserMenu />
        </div>
      </div>
      {showSearch ? (
        <div className="border-t border-[var(--fo-hairline)] px-4 py-2 md:hidden">
          <PatientSearch mode="navigate" />
        </div>
      ) : null}
      <MobileNavRow />
    </header>
  )
}
