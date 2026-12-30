import { SourceCodeLink } from '../sourceCode'
import { Card, PageHeader } from '../ui'

/**
 * One page for credits and required notices, opened from the account menu (Vimal's list, 30 Dec).
 * Today it holds only the source offer (D76, D87); credit lines join it once they are agreed.
 */
export function CreditsPage() {
  return (
    <>
      <PageHeader title="Credits" description="Notices for this patient portal." />
      <Card title="Source code">
        <p className="text-sm text-ink">You can download the source code of the version you are using.</p>
        <SourceCodeLink className="mt-1 inline-flex min-h-11 items-center text-sm font-medium text-primary-700 underline underline-offset-2 hover:text-primary-800" />
      </Card>
    </>
  )
}
