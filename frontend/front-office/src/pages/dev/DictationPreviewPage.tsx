// DEV ONLY (never in a build): a page to try the dictation field (D126) before a screen uses it.
// Start the dev server with VITE_FEATURE_DICTATION_FIELDS=on to see the mic. Nothing is sent or stored.
import { useState } from 'react'
import { DictationField } from '../../components/ui/DictationField'

export function DictationPreviewPage() {
  const [value, setValue] = useState('')
  return (
    <div className="mx-auto max-w-xl space-y-4 p-6">
      <h1 className="text-xl font-semibold text-ink">Dictation field (dev preview)</h1>
      <DictationField id="dictation-preview" label="Why is it turned off?" hint="Type, or press the mic and speak." value={value} onChange={setValue} />
    </div>
  )
}
