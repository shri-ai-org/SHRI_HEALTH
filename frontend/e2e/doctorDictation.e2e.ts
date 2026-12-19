import { randomInt, randomUUID } from 'node:crypto'
import { expect, test, type APIRequestContext, type Page } from '@playwright/test'

import { nextSlotToday } from './nextSlot'

// D126 on the doctors' portal: a free-text field gains a mic only in a build with
// VITE_FEATURE_DICTATION_FIELDS=on (the server on 5197); the default build (5191) shows none. The
// follow-up screen (S-06-19) on a checked-in visit, against the real API; the browser's recogniser
// and microphone are stand-ins, so nothing is heard and no audio leaves the page. The words go
// only into the field: no request carries them. Synthetic patients only.

const DOCTORS_URL = 'http://localhost:5191'
const DICTATION_URL = 'http://localhost:5197'
const SAID = 'Recheck blood pressure in the morning.'
const surname = () => `Testdictate${Array.from({ length: 6 }, () => String.fromCharCode(97 + randomInt(26))).join('')}`

async function ok<T>(res: Awaited<ReturnType<APIRequestContext['get']>>, status = 200): Promise<T> {
  expect(res.status(), await res.text()).toBe(status)
  return (await res.json()) as T
}

/** Register, book the next free slot today and check in, as the front desk: the encounter's ID. */
async function checkedInVisit(desk: APIRequestContext): Promise<string> {
  const patient = await ok<{ id: string }>(await desk.post('/api/v1/patients', {
    headers: { 'Idempotency-Key': randomUUID() },
    data: { name: { family: surname(), given: ['Rowan'] }, birthDate: `19${randomInt(50, 99)}-0${randomInt(1, 9)}-1${randomInt(0, 9)}` },
  }), 201)
  const facilities = await ok<{ items: { id: string; timeZone: string }[] }>(await desk.get('/api/v1/booking/facilities'))
  const facility = facilities.items[0]
  const types = await ok<{ items: { id: string }[] }>(await desk.get('/api/v1/booking/appointment-types'))
  const appointmentTypeId = types.items[0].id
  const slot = await nextSlotToday(desk, facility, appointmentTypeId)
  const appointment = await ok<{ id: string }>(await desk.post('/api/v1/appointments', {
    headers: { 'Idempotency-Key': randomUUID() },
    data: { patientId: patient.id, providerId: slot.providerId, facilityId: facility.id,
            appointmentTypeId, startAt: slot.startAt, ...(slot.overbook ? { overbook: true } : {}) },
  }), 201)
  const checkIn = await ok<{ encounterId: string }>(await desk.post(
    `/api/v1/appointments/${appointment.id}/check-in`,
    { headers: { 'Idempotency-Key': randomUUID() }, data: { selfPay: true } }))
  return checkIn.encounterId
}

/** The browser's recogniser and microphone: every take hears `said`. */
async function hearing(page: Page, said: string) {
  await page.addInitScript((words: string) => {
    class StandInRecognition {
      lang = 'en-US'
      continuous = true
      interimResults = true
      maxAlternatives = 1
      onresult: ((e: unknown) => void) | null = null
      onerror: ((e: unknown) => void) | null = null
      onend: (() => void) | null = null
      start() {
        setTimeout(() => {
          const result = Object.assign([{ transcript: words, confidence: 0.92 }], { isFinal: true })
          this.onresult?.({ resultIndex: 0, results: [result] })
        }, 150)
      }
      stop() {
        setTimeout(() => this.onend?.(), 10)
      }
      abort() {}
    }
    const g = globalThis as unknown as {
      navigator: { mediaDevices: { getUserMedia: () => Promise<unknown> } }
      AudioContext: new () => { createMediaStreamDestination: () => { stream: unknown } }
    }
    Object.assign(globalThis, { SpeechRecognition: StandInRecognition, webkitSpeechRecognition: StandInRecognition })
    g.navigator.mediaDevices.getUserMedia = async () => new g.AudioContext().createMediaStreamDestination().stream
  }, said)
}

test('with the flag on, a spoken note lands in the follow-up note as editable text', async ({ page, request }) => {
  const encounter = await checkedInVisit(request)
  await hearing(page, SAID)
  const sent: string[] = []
  page.on('request', (r) => sent.push(`${r.url()} ${r.postData() ?? ''}`))
  await page.goto(`${DICTATION_URL}/encounter/${encounter}/follow-up`)
  await expect(page.getByTestId('fu-status')).toHaveText('No revisit asked for yet.')

  const form = page.getByRole('form', { name: 'Follow-up' })
  const note = form.getByLabel('Note for the front desk (optional)')
  await note.fill('Front desk:')
  await form.getByRole('button', { name: 'Dictate into note for the front desk' }).click()
  await expect(note).toHaveValue(`Front desk: ${SAID}`)
  await form.getByRole('button', { name: 'Stop dictating into note for the front desk' }).click()
  await expect(form.getByRole('button', { name: 'Dictate into note for the front desk' })).toBeVisible()
  await expect(note).toBeFocused()
  await expect(note).toBeEditable()
  await expect(form.getByText('Dictation added to note for the front desk. Review it before you save.')).toBeAttached()

  // The doctor can still change it, and nothing carried the words anywhere.
  await note.press('End')
  await note.pressSequentially(' Thanks.')
  await expect(note).toHaveValue(`Front desk: ${SAID} Thanks.`)
  expect(sent.filter((s) => s.includes('Recheck'))).toEqual([])
})

test('with the flag off (the default build), the follow-up screen shows no new mic', async ({ page, request }) => {
  const encounter = await checkedInVisit(request)
  await page.goto(`${DOCTORS_URL}/encounter/${encounter}/follow-up`)
  await expect(page.getByTestId('fu-status')).toHaveText('No revisit asked for yet.')
  const form = page.getByRole('form', { name: 'Follow-up' })
  await expect(form.getByLabel('Note for the front desk (optional)')).toBeVisible()
  await expect(page.getByRole('button', { name: /dictat/i })).toHaveCount(0)
})
