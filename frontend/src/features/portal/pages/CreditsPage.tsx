import { IMAGE_CREDITS, LOINC_NOTICE, SOFTWARE_CREDITS, type Credit } from '../../../lib/credits'
import { SourceCodeLink } from '../sourceCode'
import { Card, PageHeader } from '../ui'

const LINK = 'inline-flex min-h-11 items-center font-medium text-primary-700 underline underline-offset-2 hover:text-primary-800'

function Credits({ items }: { items: Credit[] }) {
  return (
    <ul className="divide-y divide-(--accent-line)">
      {items.map((c) => (
        <li key={c.what} className="py-3 text-sm text-ink first:pt-0 last:pb-0">
          <p className="font-semibold">{c.what}</p>
          <p className="mt-0.5">{c.who}</p>
          {c.changes ? <p className="mt-0.5 text-ink-muted">Changes: {c.changes}</p> : null}
          <p className="flex flex-wrap gap-x-4">
            {c.source ? <a href={c.source} target="_blank" rel="noopener noreferrer" className={LINK}>Source</a> : null}
            <a href={c.licenseUrl} target="_blank" rel="noopener noreferrer" className={LINK}>{c.license}</a>
          </p>
        </li>
      ))}
    </ul>
  )
}

/**
 * One page for credits and required notices, opened from the account menu (Vimal, 30 Dec, #85
 * 8220534068): the same lists as the doctors' portal and the front office, from src/lib/credits.
 * Always on.
 */
export function CreditsPage() {
  return (
    <>
      <PageHeader title="Credits" description="Images, software and notices used in Shri-AI Health." />
      <div className="space-y-4">
        <Card title="Images"><Credits items={IMAGE_CREDITS} /></Card>
        <Card title="AI software"><Credits items={SOFTWARE_CREDITS} /></Card>
        <Card title="Medical codes">
          <p className="text-sm text-ink">
            {LOINC_NOTICE.before}
            <a href={LOINC_NOTICE.site} target="_blank" rel="noopener noreferrer" className={LINK}>{LOINC_NOTICE.site}</a>
            {LOINC_NOTICE.middle}
            <a href={LOINC_NOTICE.license} target="_blank" rel="noopener noreferrer" className={LINK}>{LOINC_NOTICE.license}</a>
            {LOINC_NOTICE.after}
          </p>
        </Card>
        <Card title="Source code">
          <p className="text-sm text-ink">You can download the source code of the version you are using.</p>
          <SourceCodeLink className={`${LINK} mt-1 text-sm`} />
        </Card>
      </div>
    </>
  )
}
