import type { ReactNode } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { AlertCircle, HandCoins, ReceiptText, Wallet } from 'lucide-react'
import { PageHeader } from '../components/layout/PageHeader'
import { Card } from '../components/ui/Card'
import { Button } from '../components/ui/Button'
import { StatFilter } from '../components/ui/StatFilter'
import type { StatFilterItem } from '../components/ui/StatFilter'
import { PaymentIllustration } from '../components/ui/illustrations/PaymentIllustration'
import { PaymentsTable } from '../components/payment/PaymentsTable'
import { useStoreValue } from '../hooks/useStore'
import { getBillingOverview, getBillsByFilter } from '../domain/selectors'
import type { BillFilter } from '../domain/selectors'
import { CurrencyIcon, formatMoney, isBillDue } from '../utils/billing'
import { printBill } from '../utils/printBill'
import { REAL_API } from '../../shri-health/client'
import { WorkInProgress } from '../../../src/design-system'
import { foRedesignOn } from '../../shri-health/foRedesign'
import { Card as FoCard, CardTitle, SegmentedFilter, StatStrip } from '../components/v2'

/** The redesign (VITE_FEATURE_FO_REDESIGN, off by default). */
const V2 = foRedesignOn()

const FILTERS: BillFilter[] = ['due', 'failed', 'collected-today', 'all']

function readFilter(search: string): BillFilter {
  const value = new URLSearchParams(search).get('filter')
  return FILTERS.includes(value as BillFilter) ? (value as BillFilter) : 'due'
}

const EMPTY_TITLE: Record<BillFilter, string> = {
  due: 'No payment pending',
  failed: 'No failed payments',
  'collected-today': 'Nothing received yet today',
  all: 'No payments yet',
}

/** With the SHRI_HEALTH API there is no billing service yet: the page says what it will do, and
 *  reads nothing (#85, 16 Nov). The sample mode keeps the billing counter's page. */
export function BillingPage() {
  return REAL_API ? <BillingWorkInProgress /> : <BillingCounterPage />
}

function BillingWorkInProgress() {
  return (
    <div>
      <PageHeader
        title="Payments"
        illustration={<PaymentIllustration className="h-8 w-8" />}
        illustrationTone="stable"
      />
      <div className={V2 ? 'mt-6' : 'mt-4 sm:mt-5'}>
        <Frame accentTone="stable">
          <WorkInProgress description="Billing will show charges, payments and balances for each visit." />
        </Frame>
      </div>
    </div>
  )
}

/** Payment Status, to view only: Care Entry raises and prints bills, the
 *  patient pays at the bill counter, and this page tracks the result. What is pending, what failed, what the
 *  counter received today, and every bill — each figure is also the filter
 *  for the list under it; a bill opens to its items and history. */
function BillingCounterPage() {
  const location = useLocation()
  const navigate = useNavigate()
  const filter = readFilter(location.search)
  const overview = useStoreValue(getBillingOverview)
  const bills = useStoreValue(getBillsByFilter, filter)

  function selectFilter(next: BillFilter) {
    const query = new URLSearchParams(location.search)
    query.set('filter', next)
    // A filter is a view of this page, not a place — don't fill history.
    navigate({ search: `?${query.toString()}` }, { replace: true })
  }

  const items: StatFilterItem<BillFilter>[] = [
    { key: 'due', label: 'Payment pending', value: formatMoney(overview.dueAmount), tone: 'warning', icon: HandCoins },
    { key: 'failed', label: 'Payment failed', value: overview.failedCount, tone: 'critical', icon: AlertCircle },
    {
      key: 'collected-today',
      label: 'Payment received today',
      value: formatMoney(overview.collectedToday),
      tone: 'stable',
      icon: CurrencyIcon,
    },
    { key: 'all', label: 'Total payments', value: overview.allCount, tone: 'info', icon: ReceiptText },
  ]

  return (
    <div>
      <PageHeader
        title="Payments"
        illustration={<PaymentIllustration className="h-8 w-8" />}
        illustrationTone="stable"
      />

      <div className={V2 ? 'mt-4 flex flex-col gap-4 sm:mt-6 sm:gap-6' : 'flex flex-col gap-4 sm:gap-5 mt-4 sm:mt-5'}>
        {/* The redesign: the two amounts in a card (each still filters), then the table card with
            the four filters as segments in its header. */}
        {V2 ? (
          <>
            <FoCard flush aria-label="Payments today" className="px-5 py-2 sm:px-6">
              <StatStrip
                label="Payments today"
                stats={[
                  { label: 'Payment pending', value: formatMoney(overview.dueAmount), family: 'warn', onSelect: () => selectFilter('due'), selected: filter === 'due' },
                  { label: 'Payment received today', value: formatMoney(overview.collectedToday), family: 'done', onSelect: () => selectFilter('collected-today'), selected: filter === 'collected-today' },
                ]}
              />
            </FoCard>
          </>
        ) : (
          <StatFilter label="Show payments" items={items} selected={filter} onSelect={selectFilter} />
        )}

        <Frame accentTone="stable" header={V2 ? (
          <div className="flex flex-col gap-3">
          <CardTitle label="Payments" count={overview.allCount} icon={Wallet} family="done" />
          <SegmentedFilter
              label="Show payments"
              value={filter}
              onChange={selectFilter}
              segments={[
                { key: 'due', label: 'Payment pending' },
                { key: 'failed', label: 'Payment failed', count: overview.failedCount },
                { key: 'collected-today', label: 'Received today' },
                { key: 'all', label: 'All payments', count: overview.allCount },
              ]}
            />
          </div>
        ) : null}>
          <PaymentsTable
            payments={bills}
            showBalance
            emptyTitle={EMPTY_TITLE[filter]}
            renderActions={(payment) => (
              <>
                {isBillDue(payment) ? (
                  <Button size="sm" variant="ghost" onClick={() => printBill(payment.paymentId)}>
                    Print bill
                  </Button>
                ) : null}
                <Button size="sm" variant="secondary" onClick={() => navigate(`/payments/${payment.paymentId}`)}>
                  Bill details
                </Button>
              </>
            )}
          />
        </Frame>
      </div>
    </div>
  )
}

/** The table's frame: main's card, or (redesign) a card with the filter in its header. */
function Frame({ header, children }: { accentTone: 'stable'; header?: ReactNode; children: ReactNode }) {
  return V2 ? (
    <FoCard flush aria-label="Payments" className="overflow-hidden">
      {header ? <div className="border-b border-[var(--fo-hairline)] px-5 py-4 sm:px-6">{header}</div> : null}
      {children}
    </FoCard>
  ) : (
    <Card accentTone="stable">{children}</Card>
  )
}
