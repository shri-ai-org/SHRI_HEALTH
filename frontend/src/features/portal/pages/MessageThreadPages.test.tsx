import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactNode } from 'react'
import { ApiError } from '../../../api/client'
import type { PortalMessageThread, PortalMessageThreadSummary } from '../../../api/generated/model'
import { axeViolations } from '../../../test/axe'
import { PortalApiContext, type PortalApi } from '../api/portalApi'
import { ClinicZone } from '../clinicZone'
import { pathEnabled } from '../features'
import { welcomeLine } from './HomePage'
import { PortalRouter } from '../router'
import { MessageThreadPage, MessageThreadsPage, NewMessagePage } from './MessageThreadPages'

// Messages on the real API (Stage 5 cut). Synthetic threads only; the API is a stand-in for the
// four thread calls the pages make.

const problem = (status: number, code: string) => new ApiError({ type: 'about:blank', title: code, status, code, requestId: `req-${status}` } as never)

const SUMMARIES: PortalMessageThreadSummary[] = [
  { id: 't1', subject: 'Question about my refill', status: 'open', createdAt: '2026-12-20T17:00:00Z', lastMessageAt: '2026-12-21T18:30:00Z', lastMessageFrom: 'clinic' },
  { id: 't2', subject: 'Parking at the clinic', status: 'closed', createdAt: '2026-11-02T17:00:00Z', lastMessageAt: '2026-11-03T17:00:00Z', lastMessageFrom: 'patient' },
]

const THREAD: PortalMessageThread = {
  ...SUMMARIES[0]!,
  messages: [
    { id: 'm1', author: 'patient', body: 'Can I get my refill early?', sentAt: '2026-12-20T17:00:00Z' },
    { id: 'm2', author: 'clinic', authorName: 'Nurse Test', body: 'Yes, it is ready on Monday.', sentAt: '2026-12-21T18:30:00Z' },
  ],
}

function setup(page: ReactNode, over: Partial<PortalApi> = {}) {
  const api = {
    listMessageThreads: vi.fn(() => Promise.resolve(SUMMARIES)),
    getMessageThread: vi.fn(() => Promise.resolve(THREAD)),
    createMessage: vi.fn(() => Promise.resolve({ ...THREAD, id: 't9' })),
    replyToMessageThread: vi.fn((_id: string, body: string) =>
      Promise.resolve({ ...THREAD, messages: [...THREAD.messages, { id: 'm3', author: 'patient' as const, body, sentAt: '2026-12-22T17:00:00Z' }] }),
    ),
    listBookingFacilities: () => Promise.resolve([{ timeZone: 'America/Los_Angeles' }]),
    ...over,
  } as unknown as PortalApi
  const { container } = render(
    <PortalApiContext.Provider value={api}>
      <PortalRouter>
        <ClinicZone>{page}</ClinicZone>
      </PortalRouter>
    </PortalApiContext.Provider>,
  )
  return { api, container }
}

describe('Messages threads', () => {
  it('lists threads with status, who wrote last and the time in clinic time, 12-hour', async () => {
    const { container } = setup(<MessageThreadsPage />)
    const list = await screen.findByRole('list', { name: 'Your messages' })
    const [first, second] = within(list).getAllByRole('listitem')
    expect(first).toHaveTextContent('Question about my refill')
    expect(first).toHaveTextContent('Open')
    expect(first).toHaveTextContent('Your care team replied')
    expect(first).toHaveTextContent('Dec 21, 2026, 10:30 AM')
    expect(within(first!).getByRole('link')).toHaveAttribute('href', '/portal/messages/t1')
    expect(second).toHaveTextContent('Closed')
    expect(second).toHaveTextContent('You wrote last')
    expect(await axeViolations(container)).toEqual([])
  })

  it('shows an empty state that says what to do next', async () => {
    setup(<MessageThreadsPage />, { listMessageThreads: () => Promise.resolve([]) })
    expect(await screen.findByText('No messages yet')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'New message' })).toBeInTheDocument()
  })

  it('shows the error with Retry and never sample messages when the read fails', async () => {
    const listMessageThreads = vi.fn().mockRejectedValueOnce(problem(503, 'service-unavailable')).mockResolvedValueOnce(SUMMARIES)
    setup(<MessageThreadsPage />, { listMessageThreads })
    expect(await screen.findByText("Couldn't load your messages")).toBeInTheDocument()
    expect(screen.queryByRole('list', { name: 'Your messages' })).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('list', { name: 'Your messages' })).toBeInTheDocument()
  })

  it('shows the permission-denied error on a 403', async () => {
    setup(<MessageThreadsPage />, { listMessageThreads: () => Promise.reject(problem(403, 'forbidden')) })
    expect(await screen.findByText("Couldn't load your messages")).toBeInTheDocument()
  })
})

describe('One thread', () => {
  it('shows the messages oldest first and sends a reply with an Idempotency-Key', async () => {
    const { api, container } = setup(<MessageThreadPage threadId="t1" />)
    const list = await screen.findByRole('list', { name: 'Messages in this conversation' })
    const items = within(list).getAllByRole('listitem')
    expect(items[0]).toHaveTextContent('You')
    expect(items[1]).toHaveTextContent('Nurse Test')
    expect(await axeViolations(container)).toEqual([])

    await userEvent.click(screen.getByRole('button', { name: 'Send reply' }))
    expect(screen.getByText('Write your reply')).toBeInTheDocument()
    expect(api.replyToMessageThread).not.toHaveBeenCalled()

    await userEvent.type(screen.getByLabelText(/^Reply/), 'Thank you')
    await userEvent.click(screen.getByRole('button', { name: 'Send reply' }))
    expect(await within(list).findByText('Thank you')).toBeInTheDocument()
    expect(api.replyToMessageThread).toHaveBeenCalledWith('t1', 'Thank you', expect.any(String))
    expect(screen.getByLabelText(/^Reply/)).toHaveValue('')
  })

  it('a thread the practice closed meanwhile reloads as closed, with New message', async () => {
    const getMessageThread = vi.fn().mockResolvedValueOnce(THREAD).mockResolvedValueOnce({ ...THREAD, status: 'closed' })
    setup(<MessageThreadPage threadId="t1" />, { getMessageThread, replyToMessageThread: () => Promise.reject(problem(409, 'invalid-state-transition')) })
    await userEvent.type(await screen.findByLabelText(/^Reply/), 'One more thing')
    await userEvent.click(screen.getByRole('button', { name: 'Send reply' }))
    expect(await screen.findByText('This conversation is closed')).toBeInTheDocument()
    expect(screen.queryByLabelText(/^Reply/)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'New message' })).toBeInTheDocument()
  })

  it('keeps the reply and says why when sending fails', async () => {
    setup(<MessageThreadPage threadId="t1" />, { replyToMessageThread: () => Promise.reject(problem(503, 'service-unavailable')) })
    await userEvent.type(await screen.findByLabelText(/^Reply/), 'Hello')
    await userEvent.click(screen.getByRole('button', { name: 'Send reply' }))
    expect(await screen.findByText('Reply not sent')).toBeInTheDocument()
    expect(screen.getByLabelText(/^Reply/)).toHaveValue('Hello')
  })
})

describe('New message', () => {
  it('checks the fields, sends, and opens the new thread', async () => {
    const { api, container } = setup(<NewMessagePage />)
    expect(await axeViolations(container)).toEqual([])
    await userEvent.click(screen.getByRole('button', { name: 'Send' }))
    expect(screen.getAllByText('Write a subject of at least 3 characters').length).toBeGreaterThan(0)
    expect(api.createMessage).not.toHaveBeenCalled()

    await userEvent.type(screen.getByLabelText(/^Subject/), 'Refill')
    await userEvent.type(screen.getByLabelText(/^Message/), 'Please refill my inhaler.')
    await userEvent.click(screen.getByRole('button', { name: 'Send' }))
    expect(api.createMessage).toHaveBeenCalledWith({ subject: 'Refill', body: 'Please refill my inhaler.' }, expect.any(String))
    expect(window.location.pathname).toBe('/portal/messages/t9')
  })
})

describe('Messages with the real API', () => {
  it('is hidden as sample-only unless the messages switch is on', () => {
    expect(pathEnabled('/messages', true, false, false)).toBe(false)
    expect(pathEnabled('/messages', true, false, true)).toBe(true)
    expect(pathEnabled('/messages/:threadId', true, false, true)).toBe(true)
    // The home page's welcome line promises messages only when Messages is there (Vimal's audit).
    expect(welcomeLine(false)).toBe('Your health and appointments in one place.')
    expect(welcomeLine(true)).toBe('Your health, appointments and messages in one place.')
  })
})
