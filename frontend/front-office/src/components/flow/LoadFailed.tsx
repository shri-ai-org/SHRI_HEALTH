import { Alert } from '../ui/Alert'
import { Button } from '../ui/Button'

/** A panel whose data could not be read: why, and a way to read it again without closing it. */
export function LoadFailed({ what = 'The visit', message, onRetry }: { what?: string; message: string; onRetry: () => void }) {
  return (
    <Alert tone="critical" live>
      <p>
        {what} could not be loaded. {message}
      </p>
      <Button size="sm" variant="secondary" className="mt-2 min-h-11" onClick={onRetry}>
        Try again
      </Button>
    </Alert>
  )
}
