// DEV ONLY (never in a build): a page to try the dictation field (D126) before a screen uses it.
// Start the dev server with VITE_FEATURE_DICTATION_FIELDS=on to see the mic. Nothing is sent or stored.
import { useState } from 'react'
import { PageHeader } from '../../components/layout/PageHeader'
import { Card, CardBody } from '../../components/ui/Card'
import { DictationField } from '../../components/ui/DictationField'

export function DictationPreviewPage() {
  const [value, setValue] = useState('')
  return (
    <div>
      <PageHeader eyebrow="Dev preview" title="Dictation field" subtitle="Voice input for free-text boxes (D126). Spoken words are processed by your browser's speech service." />
      <div className="mt-5 max-w-[40rem]">
        <Card>
          <CardBody>
            <DictationField id="dictation-preview" label="Why is it turned off?" hint="Type, or press the mic and speak." value={value} onChange={setValue} />
          </CardBody>
        </Card>
      </div>
    </div>
  )
}
