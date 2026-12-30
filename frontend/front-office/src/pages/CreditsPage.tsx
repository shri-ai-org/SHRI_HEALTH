import { FileCode2, Info } from 'lucide-react'
import { PageHeader } from '../components/layout/PageHeader'
import { Card, CardBody, CardHeader } from '../components/ui/Card'
import { SOURCE_CODE_URL } from '../../shri-health/credits'

/** One page for credits and required notices, opened from the profile menu (Vimal's list, 30 Dec).
 *  Today it holds only the source offer; credit lines join it once they are agreed. */
export function CreditsPage() {
  return (
    <div className="space-y-4">
      <PageHeader title="Credits" subtitle="Notices for this app." illustration={<Info className="h-7 w-7" aria-hidden="true" />} illustrationTone="info" />
      <Card accentTone="info">
        <CardHeader icon={FileCode2} iconTone="info" title="Source code" />
        <CardBody>
          <p className="text-sm text-ink">You can download the source code of the version you are using.</p>
          <a
            href={SOURCE_CODE_URL}
            className="focus-ring mt-1 inline-flex min-h-11 items-center rounded text-sm font-medium text-primary-700 underline underline-offset-2 hover:text-primary-800"
          >
            Source code
          </a>
        </CardBody>
      </Card>
    </div>
  )
}
