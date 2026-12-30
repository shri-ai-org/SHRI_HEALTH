import type { ReactNode } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { Copy, UserPlus, Users, Search } from 'lucide-react'
import { PageHeader } from '../components/layout/PageHeader'
import { PatientIllustration } from '../components/ui/illustrations/PatientIllustration'
import { Card } from '../components/ui/Card'
import { Button } from '../components/ui/Button'
import { Badge } from '../components/ui/Badge'
import { Avatar } from '../components/ui/Avatar'
import { EmptyState } from '../components/ui/EmptyState'
import { ResponsiveTable } from '../components/ui/ResponsiveTable'
import type { Column } from '../components/ui/ResponsiveTable'
import { StatFilter } from '../components/ui/StatFilter'
import type { StatFilterItem } from '../components/ui/StatFilter'
import { useStoreValue } from '../hooks/useStore'
import { useNow } from '../hooks/useNow'
import { getPatientRows } from '../domain/patientSelectors'
import type { PatientListRow } from '../domain/patientSelectors'
import { todayKey } from '../domain/time'
import { formatMoney } from '../utils/billing'
import { initialsOf } from '../utils/format'
import { REAL_API } from '../../shri-health/client'
import { PatientsTabs } from '../components/patient/PatientsTabs'
import { PatientStatusIcons } from '../components/patient/PatientStatusIcons'
import { usePatientCareStatus } from '../hooks/useCareStatus'
import { foRedesignOn } from '../../shri-health/foRedesign'
import { Card as FoCard, CardTitle, SegmentedFilter } from '../components/v2'
import { PatientSearch } from '../components/patient/PatientSearch'
import { cn } from '../utils/cn'

/** The redesign (VITE_FEATURE_FO_REDESIGN, off by default). */
const V2 = foRedesignOn()

type PatientFilter = 'all' | 'duplicates'

const FILTERS: PatientFilter[] = ['all', 'duplicates']

function readFilter(search: string): PatientFilter {
  const value = new URLSearchParams(search).get('filter')
  return FILTERS.includes(value as PatientFilter) ? (value as PatientFilter) : 'all'
}

const EMPTY_TITLE: Record<PatientFilter, string> = {
  all: REAL_API ? 'No patients booked in the last 31 days' : 'No patients yet',
  duplicates: 'No possible duplicates',
}

/**
 * Every registered patient, newest first — each figure is also the filter.
 * A row opens the patient's profile, where everything for them is done;
 * finding someone is the search in the app bar, so there is no second box.
 */
export function PatientsPage() {
  const location = useLocation()
  const navigate = useNavigate()
  const now = useNow(60000)
  const filter = readFilter(location.search)
  const rows = useStoreValue(getPatientRows)
  const care = usePatientCareStatus()

  const today = todayKey(new Date(now))
  const isToday = (row: PatientListRow) => todayKey(new Date(row.patient.createdAt)) === today
  const lists: Record<PatientFilter, PatientListRow[]> = {
    all: rows,
    duplicates: rows.filter((row) => row.duplicate),
  }
  const shown = lists[filter]

  function selectFilter(next: PatientFilter) {
    const query = new URLSearchParams(location.search)
    query.set('filter', next)
    // A filter is a view of this page, not a place — don't fill history.
    navigate({ search: `?${query.toString()}` }, { replace: true })
  }

  const items: StatFilterItem<PatientFilter>[] = [
    { key: 'all', label: REAL_API ? 'Recent patients' : 'All patients', value: rows.length, tone: 'info', icon: Users },
    { key: 'duplicates', label: 'Possible duplicates', value: lists.duplicates.length, tone: 'warning', icon: Copy },
  ]

  // The profile's address is the patient's ID, never the MRN (D13).
  const openPatient = (patientId: string) => navigate(`/patients/${patientId}`)

  const columns: Column<PatientListRow>[] = [
    {
      key: 'patient',
      header: 'Patient',
      mobile: 'title',
      sortValue: (row) => row.patient.name,
      cell: ({ patient }) => (
        <div className="flex min-w-0 items-center gap-2.5">
          {/* In the table only — a phone card keeps the room for the name. */}
          <span className="hidden shrink-0 tbl:inline-flex">
            <Avatar name={patient.name} initials={initialsOf(patient.name)} size="sm" />
          </span>
          <div className="min-w-0">
            <span className="flex min-w-0 items-center gap-1.5">
              <span className={cn('truncate text-ink tbl:whitespace-nowrap', V2 ? 'text-[15px] font-semibold' : 'font-medium')}>{patient.name}</span>
              <PatientStatusIcons status={care[patient.patientId]} showDetail />
            </span>
          </div>
        </div>
      ),
    },
    {
      key: 'ageSex',
      header: 'Age / Sex',
      className: 'whitespace-nowrap text-ink-muted',
      sortValue: (row) => row.patient.age ?? -1,
      cell: ({ patient }) => `${patient.age ?? '—'} · ${patient.sex}`,
    },
    // With the SHRI_HEALTH API: the practice's MRN (D41), the US phone, and no ABHA column (US display change, 2026-11-04).
    { key: 'uhid', header: REAL_API ? 'MRN' : 'UHID', className: 'whitespace-nowrap tabular-nums text-ink-muted', sortValue: (row) => row.patient.uhid, cell: ({ patient }) => patient.uhid },
    { key: 'mobile', header: REAL_API ? 'Phone' : 'Mobile', className: 'whitespace-nowrap tabular-nums text-ink-muted', cell: ({ patient }) => patient.mobile },
    ...(REAL_API ? [] : ([{
      key: 'abha',
      header: 'ABHA',
      className: 'text-ink-muted',
      cell: ({ patient }) => (
        <span className="block tbl:max-w-[9rem] tbl:truncate xl:max-w-[12rem]" title={patient.abhaId ?? undefined}>
          {patient.abhaId ?? '—'}
        </span>
      ),
    }] as Column<PatientListRow>[])),
    {
      key: 'now',
      header: 'Now',
      mobile: 'aside',
      cell: (row) => (
        <div className="flex flex-wrap justify-end gap-1.5 tbl:max-w-[13rem] tbl:justify-start">
          {isToday(row) ? <Badge tone="stable">Registered today</Badge> : null}
          {row.due > 0 ? (
            <Badge tone={row.failed ? 'critical' : 'warning'}>
              {row.failed ? 'Payment failed' : 'Payment pending'} · {formatMoney(row.due)}
            </Badge>
          ) : null}
          {row.duplicate ? <Badge tone="warning">Possible duplicate</Badge> : null}
        </div>
      ),
    },
  ]

  return (
    <div>
      <PageHeader
        title="Patients"
        illustration={<PatientIllustration className="h-8 w-8" />}
        illustrationTone="teal"
        actions={
          <Button onClick={() => navigate('/register/new')}>
            <UserPlus className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
            {/* "Register" alone fits beside the title on a phone. */}
            <span className="sm:hidden">Register</span>
            <span className="hidden sm:inline">Register Patient</span>
          </Button>
        }
        tabs={<PatientsTabs />}
      />

      <div className={V2 ? 'mt-4 flex flex-col gap-4 sm:mt-6 sm:gap-6' : 'flex flex-col gap-4 sm:gap-5 mt-4 sm:mt-5'}>
        {/* The redesign: search first (the top bar's search steps aside on this page, so "/" comes
            here), then the counts as an inline filter, then the table on the page. */}
        {V2 ? (
          <>
            <FoCard aria-labelledby="find-patient" className="flex flex-col gap-3">
              <CardTitle id="find-patient" label="Find a patient" icon={Search} family="clinical" />
              <PatientSearch mode="navigate" />
            </FoCard>
          </>
        ) : (
          <StatFilter label="Show patients" items={items} selected={filter} onSelect={selectFilter} columns="sm:grid-cols-3" />
        )}

        <ListFrame
          header={
            <div className="flex flex-col gap-3">
              <CardTitle label={REAL_API ? 'Recent patients' : 'All patients'} count={rows.length} icon={Users} family="clinical" />
              <SegmentedFilter label="Show patients" value={filter} onChange={selectFilter} segments={items.map((item) => ({ key: item.key, label: item.label, count: typeof item.value === 'number' ? item.value : undefined }))} />
            </div>
          }
        >
          {shown.length === 0 ? (
            <EmptyState illustration={<PatientIllustration className="h-12 w-12" />} title={EMPTY_TITLE[filter]} />
          ) : (
            <ResponsiveTable
              rows={shown}
              columns={columns}
              rowKey={(row) => row.patient.patientId}
              onRowClick={(row) => openPatient(row.patient.patientId)}
              rowLabel={(row) => `Open ${row.patient.name}`}
              caption="Patients"
            />
          )}
        </ListFrame>
      </div>
    </div>
  )
}

/** The list's frame: main's teal-accented card, or (redesign) a card with the filter in its header. */
function ListFrame({ header, children }: { header: ReactNode; children: ReactNode }) {
  return V2 ? (
    <FoCard flush aria-label="Patients" className="overflow-hidden">
      <div className="border-b border-[var(--fo-hairline)] px-5 py-4 sm:px-6">{header}</div>
      {children}
    </FoCard>
  ) : (
    <Card accentTone="teal">{children}</Card>
  )
}
