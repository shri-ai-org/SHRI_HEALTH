// Must come first: in DEV it writes the harness flags into localStorage before
// any persisted store reads them, and exposes the `window.__*` hooks the
// verify scripts use. See the note in src/e2e.ts; none of it reaches `dist`.
import '../e2e'

import { StrictMode, Suspense, use, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'

import { SessionProvider } from '../../../src/api/session'
import { loadClinic } from '../../shri-health/opd'
import { LiveCallGuard } from './app/LiveCallGuard'
import ShriApp from './ShriApp'
import './theme/index.css'

const root = document.getElementById('root')
if (!root) throw new Error('#root is missing from index.html')

// Which build this is, for support and the deploy kit's release check (deploy.sh greps the bundle
// for "commit <release>"): kept on <html> as data-build, never shown on screen (the visible stamp
// is development-only since #429).
document.documentElement.dataset.build = `Version ${__BUILD_STAMP__} · commit ${__BUILD_COMMIT__}`

// SHRI_API=real: the clinic's time zone first, so the first screen already shows the clinic's time
// (D40). If the server can't be reached the app opens anyway, in the browser's time.
const ready = typeof __SHRI_REAL_API__ !== 'undefined' && __SHRI_REAL_API__ ? loadClinic().catch((err: unknown) => console.error('[clinic]', err)) : Promise.resolve()

/** The screens, once the clinic is read. The session is read meanwhile, not after it. */
function AfterClinic({ children }: { children: ReactNode }) {
  use(ready)
  return children
}

createRoot(root).render(
  <StrictMode>
    <SessionProvider>
      <Suspense fallback={null}>
        <AfterClinic>
          <BrowserRouter basename={import.meta.env.BASE_URL}>
            <LiveCallGuard>
              <ShriApp />
            </LiveCallGuard>
          </BrowserRouter>
        </AfterClinic>
      </Suspense>
    </SessionProvider>
  </StrictMode>,
)
