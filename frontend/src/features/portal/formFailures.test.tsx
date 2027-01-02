import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactElement } from 'react'
import { ApiError } from '../../api/client'
import type { PortalAppointment, PortalMessageThread } from '../../api/generated/model'
import { ToastProvider, type FieldError } from '../../design-system'
import { createMockPortalApi } from './api/mockPortalApi'
import { PortalApiContext, type PortalApi } from './api/portalApi'
import { DemographicsPage, ESignaturePage } from './pages/AccountPages'
import { UpcomingAppointmentPage } from './pages/appointments/AppointmentPages'
import { DemoSignInForm } from './pages/auth/DemoSignInForm'
import { SetUpAccountPage } from './pages/auth/SetUpAccountPage'
import { MessageThreadPage, NewMessagePage } from './pages/MessageThreadPages'
import { PortalRouter } from './router'

// Every form in the portal, against every way a request can fail: a plain reason, what to do next,
// focus on it, and everything the patient entered still there. Synthetic data only.

const refused = (status: number, code: string, errors?: FieldError[]) => new ApiError({ type: 'about:blank', title: code, status, code, ...(errors ? { errors } : {}) }, new Headers(), status === 0)

const FAILURES: Array<[string, ApiError]> = [
  ['400', refused(400, 'malformed-request')],
  ['422 naming no field', refused(422, 'business-rule-violation')],
  ['422 for a reused key', refused(422, 'idempotency-key-reused')],
  ['409', refused(409, 'invalid-state-transition')],
  ['403', refused(403, 'permission-denied')],
  ['404', refused(404, 'not-found')],
  ['500', refused(500, 'internal-error')],
  ['503', refused(503, 'service-unavailable')],
  ['no network', refused(0, 'service-unavailable')],
]
/** Words for staff, or about things that aren't on the screen. */
const WRONG_WORDS = /highlighted|your role|administrator|reference below|support|unexpected|record's status/i
const NEXT_STEP = /try again|call (the|your) clinic|reload|go back|start a new message/i

const appointment = {
  id: '11111111-1111-4111-8111-111111111111',
  startAt: new Date(Date.now() + 5 * 86_400_000).toISOString(),
  endAt: new Date(Date.now() + 5 * 86_400_000 + 1_200_000).toISOString(),
  timeZone: 'America/Los_Angeles',
  status: 'booked',
  facility: { id: 'f', name: 'Main Street Clinic' },
  provider: { id: 'p', displayName: 'Dr. Olivia Grant' },
  appointmentType: { id: 't', name: 'Follow-up visit' },
  telehealth: false,
  canCancel: true,
  canReschedule: true,
} as unknown as PortalAppointment
const thread = {
  id: '22222222-2222-4222-8222-222222222222',
  subject: 'Inhaler question',
  status: 'open',
  unreadCount: 0,
  lastMessageAt: new Date().toISOString(),
  messages: [{ id: 'm1', author: 'patient', body: 'Hello', sentAt: new Date().toISOString() }],
} as unknown as PortalMessageThread
const profile = {
  name: { given: ['Ramona'], family: 'Kuhlman' },
  birthDate: '1984-07-19',
  phones: [],
  email: 'ramona980@example.com',
  address: { lines: ['48 Placeholder St'], city: 'Springfield', state: 'IL', postalCode: '62704', country: 'US' },
  pendingChangeRequests: [],
}

type User = ReturnType<typeof userEvent.setup>
interface FormCase {
  call: keyof PortalApi
  page: ReactElement
  fill: (user: User) => Promise<void>
  send: string
  kept: () => HTMLElement
  value: string
  /** These answers are explained at a field (or move on) by design: see the form's own tests. */
  skip?: string[]
}

const FORMS: Record<string, FormCase> = {
  'cancel an appointment': {
    call: 'cancelAppointment',
    page: <UpcomingAppointmentPage appointmentId={appointment.id} />,
    fill: async (user) => {
      await user.click(await screen.findByRole('button', { name: 'Cancel Appointment' }))
      await user.type(await screen.findByLabelText(/Reason for canceling/), 'I feel better')
    },
    send: 'Cancel appointment',
    kept: () => screen.getByLabelText(/Reason for canceling/),
    value: 'I feel better',
  },
  'reply to a message': {
    call: 'replyToMessageThread',
    page: <MessageThreadPage threadId={thread.id} />,
    fill: async (user) => user.type(await screen.findByLabelText(/^Reply/), 'Thank you'),
    send: 'Send reply',
    kept: () => screen.getByLabelText(/^Reply/),
    value: 'Thank you',
    skip: ['409'],
  },
  'write a message': {
    call: 'createMessage',
    page: <NewMessagePage />,
    fill: async (user) => {
      await user.type(screen.getByLabelText(/Subject/), 'Inhaler')
      await user.type(screen.getByLabelText(/^Message/), 'May I use it twice?')
    },
    send: 'Send',
    kept: () => screen.getByLabelText(/^Message/),
    value: 'May I use it twice?',
  },
  'change the profile': {
    call: 'requestChange',
    page: <DemographicsPage />,
    fill: async (user) => {
      const city = await screen.findByLabelText(/City/)
      await user.clear(city)
      await user.type(city, 'Chatham')
    },
    send: 'Send changes',
    kept: () => screen.getByLabelText(/City/),
    value: 'Chatham',
  },
  'set up the account': {
    call: 'enroll',
    page: <SetUpAccountPage />,
    fill: async (user) => user.type(screen.getByRole('textbox', { name: /Date of birth/ }), '07/19/1984'),
    send: 'Continue',
    kept: () => screen.getByRole('textbox', { name: /Date of birth/ }),
    value: '07/19/1984',
    skip: ['422 naming no field', '422 for a reused key'],
  },
  'sign in with a mobile number': {
    call: 'demoSignIn',
    page: <DemoSignInForm onSignedIn={vi.fn()} />,
    fill: async (user) => {
      await user.type(screen.getByLabelText(/Mobile number/), '4085550142')
      await user.type(screen.getByRole('textbox', { name: /Date of birth/ }), '07/19/1984')
    },
    send: 'Sign in with my mobile number',
    kept: () => screen.getByRole('textbox', { name: /Date of birth/ }),
    value: '07/19/1984',
    skip: ['422 naming no field', '422 for a reused key'],
  },
}

function show(form: FormCase, error: () => unknown) {
  const call = vi.fn<(...args: unknown[]) => Promise<never>>(() => Promise.reject(error()))
  const api = {
    ...createMockPortalApi({ latencyMs: 0 }),
    getAppointment: () => Promise.resolve(appointment),
    getMessageThread: () => Promise.resolve(thread),
    getProfile: () => Promise.resolve(profile),
    listBookingFacilities: () => Promise.resolve([{ id: 'f', name: 'Main Street Clinic', timeZone: 'America/Los_Angeles' }]),
    listAppointments: () => Promise.resolve([appointment]),
    [form.call]: call,
  } as unknown as PortalApi
  window.history.replaceState(null, '', form.call === 'enroll' ? '/portal/set-up-account#t=synthetic-invitation-token-0001' : '/portal')
  const user = userEvent.setup()
  render(
    <ToastProvider>
      <PortalApiContext.Provider value={api}>
        <PortalRouter>{form.page}</PortalRouter>
      </PortalApiContext.Provider>
    </ToastProvider>,
  )
  return { user, call }
}

describe.each(Object.entries(FORMS))('%s', (_name, form) => {
  it.each(FAILURES.filter(([why]) => !form.skip?.includes(why)))('explains a %s, says what to do next and keeps what was entered', async (why, error) => {
    const { user, call } = show(form, () => error)
    await form.fill(user)
    await user.click(screen.getByRole('button', { name: form.send }))
    const alert = (await screen.findAllByRole('alert')).at(-1) as HTMLElement
    expect(alert).toHaveTextContent(NEXT_STEP)
    expect(alert.textContent).not.toMatch(WRONG_WORDS)
    expect(form.kept()).toHaveValue(form.value)
    await waitFor(() => expect(alert.parentElement === document.activeElement || alert === document.activeElement).toBe(true))
    // Sent again: the same request after no answer, a new one after a refusal (the server keeps those).
    await user.click(screen.getByRole('button', { name: form.send }))
    await waitFor(() => expect(call).toHaveBeenCalledTimes(2))
    const key = (n: number) => call.mock.calls[n]?.at(-1)
    if (typeof key(0) === 'string' && /^[0-9a-f-]{36}$/.test(key(0) as string)) {
      if (why === '500' || why === '503' || why === 'no network') expect(key(1)).toBe(key(0))
      else expect(key(1)).not.toBe(key(0))
    }
  })
})

describe('a refusal that names a field', () => {
  const named = (pointer: string, code: string) => refused(422, 'validation-failed', [{ in: 'body', pointer, code }])
  it.each([
    ['cancel an appointment', named('/reasonText', 'too-long'), /Reason for canceling/],
    ['reply to a message', named('/body', 'too-long'), /^Reply/],
    ['write a message', named('/subject', 'too-short'), /Subject/],
    ['change the profile', named('/changes/address/postalCode', 'invalid-format'), /ZIP/],
    ['change the profile', named('/changes/emergencyContact/phone', 'invalid-format'), /Contact Number/],
  ] as Array<[string, ApiError, RegExp]>)('%s: highlights it, with its message under it', async (name, error, label) => {
    const form = FORMS[name] as FormCase
    const { user } = show(form, () => error)
    await form.fill(user)
    await user.click(screen.getByRole('button', { name: form.send }))
    await waitFor(() => expect(document.activeElement).toHaveAttribute('aria-invalid', 'true'))
    expect(document.activeElement).toHaveAccessibleName(label)
    expect(document.activeElement).toHaveAccessibleDescription(/\w/)
    expect(form.kept()).toHaveValue(form.value)
  })

  it('cancel: too late online says so', async () => {
    const form = FORMS['cancel an appointment'] as FormCase
    const { user } = show(form, () => refused(422, 'business-rule-violation', [{ in: 'body', pointer: '/startAt', code: 'out-of-range' }]))
    await form.fill(user)
    await user.click(screen.getByRole('button', { name: form.send }))
    expect(await screen.findByRole('alert')).toHaveTextContent(/too late to cancel.*call the clinic/)
  })
})

it('a message edited after a failed send is a new request', async () => {
  const form = FORMS['write a message'] as FormCase
  const { user, call } = show(form, () => refused(0, 'service-unavailable'))
  await form.fill(user)
  await user.click(screen.getByRole('button', { name: form.send }))
  await screen.findByRole('alert')
  await user.type(form.kept(), ' Thanks.')
  await user.click(screen.getByRole('button', { name: form.send }))
  await waitFor(() => expect(call).toHaveBeenCalledTimes(2))
  expect(call.mock.calls[1]?.[1]).not.toBe(call.mock.calls[0]?.[1])
})

describe('the saved signature', () => {
  it('says why it could not be read, and what to do', async () => {
    const { user } = show({ ...(FORMS['write a message'] as FormCase), call: 'getSignature', page: <ESignaturePage /> }, () => refused(500, 'internal-error'))
    await user.click(screen.getByRole('button', { name: 'View' }))
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(NEXT_STEP)
    expect(alert.textContent).not.toMatch(WRONG_WORDS)
  })
})
