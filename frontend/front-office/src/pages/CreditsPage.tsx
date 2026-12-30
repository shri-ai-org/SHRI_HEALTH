import { BookOpen, FileCode2, Image, Info, Sparkles } from 'lucide-react'
import type { ReactNode } from 'react'
import { PageHeader } from '../components/layout/PageHeader'
import { Card, CardBody, CardHeader } from '../components/ui/Card'
import { IMAGE_CREDITS, LOINC_NOTICE, SOFTWARE_CREDITS, SOURCE_CODE_URL, type Credit } from '../../../src/lib/credits'

const LINK = 'focus-ring inline-flex min-h-11 items-center rounded font-medium text-primary-700 underline underline-offset-2 hover:text-primary-800'

function Credits({ items }: { items: Credit[] }) {
  return (
    <ul className="divide-y divide-border-soft">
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

function Section({ icon, title, children }: { icon: typeof Info; title: string; children: ReactNode }) {
  return (
    <Card accentTone="info">
      <CardHeader icon={icon} iconTone="info" title={title} />
      <CardBody>{children}</CardBody>
    </Card>
  )
}

/** One page for credits and required notices, opened from the profile menu (Vimal, 30 Dec, #85
 *  8220534068): the same lists as the doctors' portal, from src/lib/credits. Always on. */
export function CreditsPage() {
  return (
    <div className="space-y-4">
      <PageHeader title="Credits" subtitle="Images, software and notices used in Shri-AI Health." illustration={<Info className="h-7 w-7" aria-hidden="true" />} illustrationTone="info" />
      <Section icon={Image} title="Images"><Credits items={IMAGE_CREDITS} /></Section>
      <Section icon={Sparkles} title="AI software"><Credits items={SOFTWARE_CREDITS} /></Section>
      <Section icon={BookOpen} title="Medical codes">
        <p className="text-sm text-ink">
          {LOINC_NOTICE.before}
          <a href={LOINC_NOTICE.site} target="_blank" rel="noopener noreferrer" className={LINK}>{LOINC_NOTICE.site}</a>
          {LOINC_NOTICE.middle}
          <a href={LOINC_NOTICE.license} target="_blank" rel="noopener noreferrer" className={LINK}>{LOINC_NOTICE.license}</a>
          {LOINC_NOTICE.after}
        </p>
      </Section>
      <Section icon={FileCode2} title="Source code">
        <p className="text-sm text-ink">You can download the source code of the version you are using.</p>
        <a href={SOURCE_CODE_URL} className={`${LINK} mt-1 text-sm`}>Source code</a>
      </Section>
    </div>
  )
}
