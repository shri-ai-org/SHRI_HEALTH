import { Download, FileHeart } from 'lucide-react'
import { useState } from 'react'
import { Alert, Button } from '../../design-system'
import { usePortalApi } from './api/portalApi'
import { toProblem } from './api/useResource'
import { failureText } from './failures'
import { portalRedesignOn } from './features'

/** The redesign's plain hairline block (VITE_FEATURE_PORTAL_REDESIGN). */
const REDESIGN = portalRedesignOn()

/**
 * "My records" (getPortalRecordDownloadUrl, D105): the patient's own record as a PDF, with only what
 * the portal shows. The link is asked for on every click, used at once in the same tab (the file
 * comes as an attachment, so the page stays) and never kept.
 */
export function RecordDownload() {
  const api = usePortalApi()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function download() {
    setBusy(true)
    setError(null)
    try {
      const { url } = await api.getRecordDownloadUrl()
      window.location.assign(url)
    } catch (err) {
      setError(failureText(toProblem(err)))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-labelledby="records-heading" className={REDESIGN ? 'h-fit overflow-hidden rounded-xl border border-(--rd-line) bg-(--rd-card)' : 'accent-health h-fit overflow-hidden rounded-2xl border border-(--accent-line) bg-surface-1 shadow-card'}>
      <h2 id="records-heading" className={REDESIGN ? 'flex items-center gap-2 border-b border-(--rd-line) px-4 py-3 text-lg font-semibold text-(--rd-ink)' : 'flex items-center gap-2 bg-linear-to-r from-(--accent) to-(--accent-2) px-4 py-3 text-base font-bold text-white'}>
        <FileHeart aria-hidden="true" size={18} /> My records
      </h2>
      <div className="space-y-3 p-4">
        <p className="text-sm text-ink-muted">Save a copy of the health record shown in this portal as a PDF.</p>
        {error ? (
          <Alert tone="critical" title="Couldn't download your records">
            {error}
          </Alert>
        ) : null}
        <Button variant="outline" loading={busy} icon={<Download aria-hidden="true" size={16} />} onClick={() => void download()}>
          Download my records
        </Button>
      </div>
    </section>
  )
}
