// DEV ONLY (never in a build): a page to try the dictation field (D126) before a screen uses it.
// Start the dev server with VITE_FEATURE_DICTATION_FIELDS=on to see the mic.
import { MessageSquareText, Mic } from 'lucide-react'
import { useState } from 'react'
import { PageHeader } from '../../components/layout/PageHeader'
import { Card, CardBody, CardHeader } from '../../components/ui/Card'
import { DictationField } from '../../components/ui/DictationField'
import { EmptyState } from '../../components/ui/EmptyState'

export function DictationPreviewPage() {
  const [value, setValue] = useState('')
  const said = value.trim()
  return (
    <div>
      <PageHeader
        eyebrow="Dev preview"
        title="Dictation field"
        subtitle="Voice input for free-text boxes (D126). Spoken words are processed by your browser's speech service."
        illustration={<Mic className="h-7 w-7" aria-hidden="true" />}
        illustrationTone="indigo"
      />
      <div className="mt-5 grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <Card accentTone="indigo">
          <CardHeader icon={Mic} iconTone="indigo" title="Try it" subtitle="Type, or press the mic and speak." />
          <CardBody>
            <DictationField id="dictation-preview" label="Why is it turned off?" hint="What you say is added after anything already typed." value={value} onChange={setValue} />
          </CardBody>
        </Card>
        <Card accentTone="teal">
          <CardHeader icon={MessageSquareText} iconTone="teal" title="What the box holds" subtitle="Updates as you type or speak." />
          <CardBody>
            {said ? (
              <p className="whitespace-pre-wrap break-words text-sm leading-relaxed text-ink">{said}</p>
            ) : (
              <EmptyState icon={MessageSquareText} title="Nothing yet" description="Press the mic and speak, or type in the box." />
            )}
          </CardBody>
        </Card>
      </div>
    </div>
  )
}
