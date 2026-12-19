import { LogIn } from 'lucide-react'
import { useState } from 'react'
import type { PortalSession } from '../../../../api/generated/model'
import { Alert, Button } from '../../../../design-system'
import { usePortalApi } from '../../api/portalApi'
import { demoSignInOn } from '../../features'
import { PASSWORD_HELP_PATH, passwordHelpOn } from '../../passwordHelp'
import { Link } from '../../router'
import { AuthLayout } from './AuthLayout'
import { DemoSignInForm } from './DemoSignInForm'

/**
 * `expired`: the idle limit passed (the timer, confirmed with the server). `ended`: the server
 * ended the session for another reason it doesn't say (a `401`: staff disabled the account, D92,
 * or it ended elsewhere), so the message makes no claim about why.
 */
export type SignedOutReason = 'signed-out' | 'expired' | 'ended'

/**
 * Sign-in happens at the patient Keycloak realm, with multi-factor (D85): this page only starts it,
 * with a full-page move to `GET /portal/auth/login`. Passwords, reset and username recovery belong
 * to the realm, so nothing here asks for them (D3).
 */
export function SignInPage({ reason, onDemoSignIn }: { reason?: SignedOutReason | undefined; onDemoSignIn?: (session: PortalSession) => void }) {
  const api = usePortalApi()
  const [busy, setBusy] = useState(false)
  // Demo servers only (D121): the mobile number and date of birth for a newly registered patient.
  const demo = demoSignInOn() && onDemoSignIn ? onDemoSignIn : null

  return (
    <AuthLayout title="Sign in" intro="Welcome. Sign in to see your health information.">
      <div className="space-y-4">
        {reason === 'expired' ? <Alert tone="info" title="For your privacy, you were signed out after a period of inactivity or at the end of your session." /> : null}
        {reason === 'ended' ? <Alert tone="info" title="Your session has ended. Please sign in again." /> : null}
        {reason === 'signed-out' ? <Alert tone="success" title="You have signed out." /> : null}

        {demo ? (
          <>
            <DemoSignInForm onSignedIn={demo} />
            <p className="border-t border-border-soft pt-4 text-sm font-semibold text-ink">Already have a portal account?</p>
          </>
        ) : null}
        <p className="text-sm text-ink-muted">You'll sign in on our secure sign-in page, then confirm it's you with an authenticator app on your phone.</p>
        <Button
          loading={busy}
          className="w-full"
          size="lg"
          icon={<LogIn aria-hidden="true" size={18} />}
          onClick={() => {
            // The page is leaving for the sign-in page; the button stays busy until it does.
            setBusy(true)
            api.startSignIn()
          }}
        >
          Sign in
        </Button>
        {passwordHelpOn() ? (
          // Demo servers (#85): the sign-in service's own reset is off there, so the clinic resets it.
          <Link to={PASSWORD_HELP_PATH} className="inline-flex min-h-11 items-center text-sm font-semibold text-primary-700 underline-offset-2 hover:underline">
            Forgot your password?
          </Link>
        ) : (
          <p className="text-sm text-ink-muted">Forgot your password? Choose "Forgot password" on the sign-in page.</p>
        )}
      </div>

      <div className="mt-6 border-t border-border-soft pt-5 text-sm text-ink-muted">
        <p className="font-semibold text-ink">New to the portal?</p>
        {/* Invitations come by email (D124): the account is set up from the emailed link, so there is no set-up link here. */}
        <p className="mt-1">Ask your clinic's front desk to email you an invitation. They'll check your ID first. Then open the link in that email to set up your account.</p>
      </div>
    </AuthLayout>
  )
}
