import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../../../src/api/client'
import { axeViolations } from '../../../../src/test/axe'
import { StaffMessagesPage } from './StaffMessagesPage'

// The staff Messages screen over stand-ins for the generated inbox client. Synthetic only.
vi.mock('@/store/session', async (actual) => ({ ...(await actual<object>()), useCurrentStaff: () => ({ id: 'u1', name: 'Test Clinician' }) }))
const replies: unknown[] = []
const completes: unknown[] = []
let listAnswer: () => Promise<unknown>
let getAnswer: (id: string) => Promise<unknown>
let replyAnswer: () => Promise<unknown>
vi.mock('../../../../src/api/generated/endpoints/inbox/inbox', () => ({
  listInboxItems: () => listAnswer(),
  getInboxItem: (id: string) => getAnswer(id),
  replyToInboxItem: (...args: unknown[]) => {
    replies.push(args)
    return replyAnswer()
  },
  completeInboxItem: (...args: unknown[]) => {
    completes.push(args)
    return Promise.resolve({ status: 200, data: {} })
  },
}))

const problem = (status: number, code: string) => new ApiError({ type: 'about:blank', title: code, status, code } as never, new Headers())
const MSG = {
  id: 'i1',
  itemType: 'patient-message',
  status: 'open',
  priority: 'routine',
  title: 'Question about my dose',
  body: 'Can I take it with food?',
  restricted: false,
  overdue: false,
  createdAt: '2026-12-27T17:00:00Z',
  patient: { id: 'p1', name: { given: ['Test'], family: 'Patient' } },
  thread: [{ event: 'comment', at: '2026-12-27T18:00:00Z', comment: 'Checking with the doctor.', by: { id: 's1', displayName: 'Nurse Demo' }, toPatient: false }],
}
const NURSE = { ...MSG, id: 'i2', itemType: 'nurse-communication', title: 'Neuro checks every 15 minutes', body: undefined, thread: [], encounterId: 'e1', createdAt: '2026-12-27T16:00:00Z' }
// A second patient message (so it has a reply box), listed as the nurse item's id.
const NURSE_AS_MSG = { ...MSG, id: 'i2', title: 'Neuro checks every 15 minutes', patient: { id: 'p2', name: { given: ['Other'], family: 'Patient' } }, thread: [] }
const ok = (data: unknown) => () => Promise.resolve({ status: 200, data })

async function show() {
  await act(async () => {
    render(
      <MemoryRouter>
        <StaffMessagesPage />
      </MemoryRouter>,
    )
  })
}

beforeEach(() => {
  // jsdom has no ResizeObserver or matchMedia, which the dialog and the fields read.
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {}, onchange: null, dispatchEvent: () => false }))
  replies.length = 0
  completes.length = 0
  listAnswer = ok({ items: [MSG, NURSE] })
  getAnswer = ok(MSG)
  replyAnswer = () => Promise.resolve({ status: 201, data: {} })
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('Messages', () => {
  it('lists both kinds, filters them, and opens a message with its thread', async () => {
    await show()
    expect(screen.getByRole('button', { name: 'All (2)' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Nurse instructions (1)' }))
    expect(screen.queryByText('Question about my dose')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'All (2)' }))
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: /Question about my dose/ }))
    })
    expect(screen.getByText('Can I take it with food?')).toBeTruthy()
    expect(screen.getByText('Checking with the doctor.')).toBeTruthy()
    expect(await axeViolations()).toEqual([])
  })

  it('sends a reply to the patient, and asks before marking done', async () => {
    await show()
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: /Question about my dose/ }))
    })
    fireEvent.click(screen.getByRole('button', { name: 'Send to patient' }))
    expect(screen.getByText('Write a reply first.')).toBeTruthy()
    expect(replies).toHaveLength(0)
    fireEvent.change(screen.getByLabelText('Reply'), { target: { value: 'Yes, with food is fine.' } })
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Send to patient' }))
    })
    expect(replies[0]).toEqual(['i1', { text: 'Yes, with food is fine.', toPatient: true }, { 'Idempotency-Key': expect.any(String) }])
    expect(screen.getByText('Reply sent to the patient.')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Mark done' }))
    expect(screen.getByText('Mark this message done?')).toBeTruthy()
  })

  it('sends a nurse instruction to the visit orders', async () => {
    getAnswer = ok(NURSE)
    await show()
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: /Neuro checks every 15 minutes/ }))
    })
    expect(screen.getByRole('link', { name: /Open the visit's orders/ }).getAttribute('href')).toBe('/encounter/e1/orders')
    expect(screen.queryByRole('button', { name: 'Send to patient' })).toBeNull()
  })

  it('shows the empty state', async () => {
    listAnswer = ok({ items: [] })
    await show()
    expect(screen.getByText(/No messages are waiting/)).toBeTruthy()
  })

  it('says when the account may not read the inbox, and offers Try again on an error', async () => {
    listAnswer = () => Promise.reject(problem(403, 'permission-denied'))
    await show()
    expect(screen.getByText("Your account can't see the messages inbox.")).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull()
    cleanup()
    listAnswer = () => Promise.reject(new Error('network'))
    await show()
    expect(screen.getByText("Couldn't read the messages.")).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy()
  })

  it('hides a restricted chart and offers no reply', async () => {
    const restricted = { ...MSG, restricted: true, patient: undefined, body: undefined, thread: [] }
    listAnswer = ok({ items: [restricted] })
    getAnswer = ok(restricted)
    await show()
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: /Restricted chart/ }))
    })
    expect(screen.getByText(/open the patient's chart with break-glass access/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Send to patient' })).toBeNull()
  })

  it('keeps the message opened last when an earlier one answers late, with its typed text', async () => {
    let answerA: (v: unknown) => void = () => {}
    getAnswer = (id) => (id === 'i1' ? new Promise((r) => (answerA = r)) : ok(NURSE_AS_MSG)())
    await show()
    fireEvent.click(screen.getByRole('button', { name: /Question about my dose/ }))
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: /Neuro checks every 15 minutes/ }))
    })
    fireEvent.change(screen.getByLabelText('Reply'), { target: { value: 'For the second patient' } })
    await act(async () => {
      answerA({ status: 200, data: MSG })
    })
    expect(screen.getByRole('heading', { name: 'Neuro checks every 15 minutes' })).toBeTruthy()
    expect((screen.getByLabelText('Reply') as HTMLTextAreaElement).value).toBe('For the second patient')
  })

  it('a send that finishes after the user moved on changes nothing on the new message', async () => {
    let finish: (v: unknown) => void = () => {}
    replyAnswer = () => new Promise((r) => (finish = r))
    getAnswer = (id) => ok(id === 'i1' ? MSG : NURSE_AS_MSG)()
    await show()
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: /Question about my dose/ }))
    })
    fireEvent.change(screen.getByLabelText('Reply'), { target: { value: 'Yes, with food is fine.' } })
    fireEvent.click(screen.getByRole('button', { name: 'Send to patient' }))
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: /Neuro checks every 15 minutes/ }))
    })
    fireEvent.change(screen.getByLabelText('Reply'), { target: { value: 'Draft for the other patient' } })
    await act(async () => {
      finish({ status: 201, data: {} })
    })
    expect(screen.getByRole('heading', { name: 'Neuro checks every 15 minutes' })).toBeTruthy()
    expect((screen.getByLabelText('Reply') as HTMLTextAreaElement).value).toBe('Draft for the other patient')
    expect(screen.queryByText('Reply sent to the patient.')).toBeNull()
  })
})
