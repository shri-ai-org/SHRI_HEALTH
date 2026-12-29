import { REAL_API } from '../../../shri-health/client'
import { indiaServicesOn } from '../../../shri-health/indiaFeatures'
import type { LucideIcon } from 'lucide-react'
import {
  ChartNoAxesCombined,
  ShieldCheck,
  FileWarning,
  IdCard,
  LayoutGrid,
  Receipt,
  Users,
} from 'lucide-react'
import type { IconTone } from '../../utils/toneHex'
import { CurrencyIcon } from '../../utils/billing'

// The shell never hard-codes menus (DESIGN_SYSTEM §8.4): the sidebar, the
// tablet rail and the phone's scrolling nav row all render from this one
// list. Places only — actions (register, schedule, admit, discharge,
// collect) start from the app-bar search or a patient's profile.

export interface NavItem {
  label: string
  path: string
  icon: LucideIcon
  /** Match the path exactly (the dashboard at "/"). */
  end?: boolean
  /** One line saying what the place holds. */
  description: string
  /** The destination's own hue: its glyph, tile and headings use it. */
  hue: IconTone
  /** SHRI_HEALTH: shown only to the administrator (role ADM; useNavGroups). */
  adminOnly?: boolean
}

export interface NavGroup {
  /** A heading for the group; the plain places have none. */
  label?: string
  items: NavItem[]
}

export const NAV_GROUPS: NavGroup[] = [
  {
    items: [
      { label: 'Dashboard', path: '/', icon: LayoutGrid, end: true, hue: 'blue', description: "Today's desk at a glance" },
      // One place for patients — everyone, outpatients and inpatients are its
      // tabs, and a patient's profile lives under it too.
      { label: 'Patients', path: '/patients', icon: Users, hue: 'teal', description: 'Everyone, outpatients and inpatients' },
      // SHRI_HEALTH: the billing counter is India-only, so with the API Payments shows the shared
      // "Work in progress" screen (#85, 16 Nov); Activity & Analytics reads sample data only.
      REAL_API
        ? { label: 'Payments', path: '/billing', icon: CurrencyIcon, hue: 'amber', description: 'Charges, payments and balances for each visit' }
        : { label: 'Payments', path: '/billing', icon: CurrencyIcon, hue: 'amber', description: 'Whether each patient’s bill is pending or paid at the billing counter' },
      ...(REAL_API ? [] : ([
        { label: 'Activity & Analytics', path: '/activity-analytics', icon: ChartNoAxesCombined, hue: 'violet', description: 'Desk activity, trends and performance' },
      ] as const)),
    ],
  },
  // Guest Pass, Enquiry & Estimate and MLC are India's: behind VITE_FEATURE_INDIA_SERVICES, off (Vimal 8146244042).
  ...(!indiaServicesOn() ? [] : ([{
    label: 'Services',
    items: [
      { label: 'Guest Pass', path: '/services/guest-pass', icon: IdCard, hue: 'pink', description: 'Passes for visitors and attendants' },
      { label: 'Enquiry & Estimate', path: '/services/enquiry', icon: Receipt, hue: 'orange', description: 'Service rates and cost estimates' },
      { label: 'MLC', path: '/services/mlc', icon: FileWarning, hue: 'red', description: 'Medico-legal case records' },
    ],
  }] as NavGroup[])),
]

export const NAV_ITEMS: NavItem[] = NAV_GROUPS.flatMap((group) => group.items)

/** SHRI_HEALTH: the Administration area (Vimal on #85, 18 Nov), for the administrator only. */
export const ADMIN_GROUP: NavGroup = {
  label: 'Administration',
  items: [{ label: 'Administration', path: '/admin', icon: ShieldCheck, hue: 'indigo', adminOnly: true, description: 'Users and roles, audit trail, FHIR view and partner messages (read only)' }],
}

/** The groups this user sees: the Administration group only for the administrator, with the API. */
export function navGroupsFor(isAdmin: boolean): NavGroup[] {
  return REAL_API && isAdmin ? [...NAV_GROUPS, ADMIN_GROUP] : NAV_GROUPS
}

/** Does `pathname` belong to this destination? */
export function isActivePath(item: Pick<NavItem, 'path' | 'end'>, pathname: string): boolean {
  if (item.end) return pathname === item.path
  return pathname === item.path || pathname.startsWith(`${item.path}/`)
}

// Document titles: `${pageTitle} · SHRI HEALTH`, longest-prefix match.
const ROUTE_TITLES: [string, string][] = [
  ['/admin', 'Administration'],
  ['/patients/outpatients', 'Outpatients'],
  ['/patients/inpatients', 'Inpatients'],
  ['/patients/', 'Patient profile'],
  ['/patients', 'Patients'],
  ['/register/new', 'Register Patient'],
  ['/doctors/register', 'Register Doctor'],
  ['/doctors/', 'Doctor profile'],
  ['/doctors', 'Doctors'],
  ['/billing', 'Payments'],
  ['/payments/', 'Bill'],
  ['/activity-analytics', 'Activity & Analytics'],
  ['/services/guest-pass/print', 'Print Guest Pass'],
  ['/services/guest-pass', 'Guest Pass'],
  ['/services/enquiry', 'Enquiry & Estimate'],
  ['/services/mlc', 'MLC'],
]

export function pageTitleFor(pathname: string): string {
  if (pathname === '/') return 'Dashboard'
  const match = ROUTE_TITLES.filter(([prefix]) => pathname.startsWith(prefix)).sort((a, b) => b[0].length - a[0].length)[0]
  return match ? match[1] : 'Care Entry'
}
