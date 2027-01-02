import { ApiError } from '../api/client'

/**
 * Whether a retry is the same request, and so keeps its Idempotency-Key: only when the server may not
 * have answered it for good (no answer, 5xx, 429, or still running). The server keeps every other
 * refusal for a day: under the old key the same one comes back even once its cause is fixed, and a
 * corrected form is refused as `idempotency-key-reused`. An error that wraps the API's one is read
 * through its `cause`; anything else never reached an answer.
 */
export function keepsKey(error: unknown): boolean {
  const e = error instanceof ApiError ? error : error instanceof Error ? error.cause : undefined
  if (!(e instanceof ApiError)) return true
  return e.networkError || e.status >= 500 || e.status === 429 || e.problem.code === 'idempotency-request-in-progress'
}
