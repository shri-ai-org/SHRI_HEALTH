import { expect, test, type Route } from '@playwright/test'

// MOCKED NETWORK: the To-do panel on My Day reading the user's own notes (D128; listTodoNotes)
// with VITE_FEATURE_TODO_NOTES=on, as the development physician. Only GET /me/todo-notes is
// answered at the browser (the route isn't on main yet); the rest is the real API. Runs against
// TODO_NOTES_URL (a doctors' portal started with the flag on) and skips without it.
// Synthetic notes only.

const URL = process.env.TODO_NOTES_URL
const json = (route: Route, status: number, body: unknown) =>
  route.fulfill({ status, contentType: status >= 400 ? 'application/problem+json' : 'application/json', body: JSON.stringify(body) })
const NOTES = [
  { id: '00000000-0000-4000-8000-0000000000e1', text: 'Call the lab about the A1c', done: false, createdAt: '2026-12-01T17:00:00Z', updatedAt: '2026-12-08T17:05:00Z', version: 1 },
  { id: '00000000-0000-4000-8000-0000000000e2', text: 'Sign the refill drafts', dueDate: '2026-12-09', done: false, createdAt: '2026-12-02T17:00:00Z', updatedAt: '2026-12-08T18:30:00Z', version: 2 },
]

test.skip(!URL, 'Set TODO_NOTES_URL to a doctors’ portal started with VITE_FEATURE_TODO_NOTES=on')

test('MOCKED: My Day lists my open to-do notes, soonest due first, with no Delete', async ({ page }) => {
  const asked: string[] = []
  await page.route('**/api/v1/me/todo-notes**', (r) => (asked.push(new globalThis.URL(r.request().url()).search), json(r, 200, { items: NOTES })))
  await page.goto(`${URL}/`)
  const list = page.getByRole('list', { name: 'To-do notes' })
  await expect(list.getByRole('listitem')).toHaveCount(2)
  await expect(list.getByRole('listitem').first()).toContainText('Sign the refill drafts')
  await expect(list.getByRole('listitem').first()).toContainText('Due Dec 9, 2026')
  await expect(page.getByRole('button', { name: /Delete this to-do note/ })).toHaveCount(0)
  expect(asked[0]).toBe('?done=false&limit=50')
})

test('MOCKED: an error offers Try again; a 403 hides the panel', async ({ page }) => {
  let status = 500
  await page.route('**/api/v1/me/todo-notes**', (r) => json(r, status, { type: 'about:blank', title: 'x', status, code: status === 403 ? 'permission-denied' : 'internal-error' }))
  await page.goto(`${URL}/`)
  await expect(page.getByText('Couldn’t load your to-do notes.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Try again' })).toBeVisible()
  status = 403
  await page.goto(`${URL}/`)
  await expect(page.getByRole('heading', { name: 'Patients Today' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'To-do' })).toHaveCount(0)
})
