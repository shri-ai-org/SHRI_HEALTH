// SHRI_HEALTH: the record's Media tab (S-06-22, #635 W11): the patient's documents (scans filed with a
// cover sheet, uploads, faxes, outside records), opened the D105 way through a one-time link; a scan
// cover sheet for the patient (a printable PDF with an eight-character code); and filing a scan by
// that code. The code goes in a request body, never a URL (D13). The server never decodes a barcode:
// staff type the code, or a scanner that types what it reads gives the same characters.

import { ApiError } from '../../src/api/client'
import { createCoverSheet, fileCoverSheetScan, listPatientDocuments, lookUpCoverSheet } from '../../src/api/generated/endpoints/documents/documents'
import { createDownloadUrl } from '../../src/api/generated/endpoints/files/files'
import type { CoverSheet, Document, DocumentCategory } from '../../src/api/generated/model'
import { uploadFileFor, type UploadStage } from '../../src/features/patients/insurance/cardPhotos'

const PAGE = 100
const MAX_PAGES = 5

/** The tab, its screen and the cover sheets are off unless the build sets VITE_FEATURE_MEDIA_TAB=on. */
export function mediaTabOn(env: Record<string, unknown> = import.meta.env): boolean {
  return env.VITE_FEATURE_MEDIA_TAB === 'on'
}

/** Each category in the words the screen shows (sentence case, U.S. wording). */
export const CATEGORY_LABEL: Record<DocumentCategory, string> = {
  consent: 'Consent',
  'outside-record': 'Outside record',
  'lab-report': 'Lab report',
  'imaging-report': 'Imaging report',
  referral: 'Referral',
  identity: 'Photo ID',
  insurance: 'Insurance',
  correspondence: 'Letter',
  'clinical-photo': 'Clinical photo',
  'after-visit-summary': 'After-visit summary',
  other: 'Other',
}

/** How a document came in; an origin this build doesn't know shows as "Other source". */
export function originLabel(origin: string): string {
  const known: Record<string, string> = { scan: 'Scan', upload: 'Upload', fax: 'Fax', generated: 'Made here', 'outside-record': 'Outside record', portal: 'Patient portal' }
  return known[origin] ?? 'Other source'
}

export type MediaList = { denied: true } | { denied: false; items: Document[]; more: boolean }

/** The patient's documents, newest first as the server sorts them (up to five pages); 403 is `denied`. */
export async function loadPatientDocuments(patientId: string): Promise<MediaList> {
  const items: Document[] = []
  let cursor: string | undefined
  try {
    for (let page = 0; page < MAX_PAGES; page++) {
      const res = await listPatientDocuments(patientId, { limit: PAGE, ...(cursor ? { cursor } : {}) })
      if (res.status !== 200) throw new Error('The documents could not be read')
      items.push(...res.data.items)
      cursor = res.data.nextCursor
      if (!cursor) break
    }
  } catch (e) {
    if (e instanceof ApiError && e.status === 403 && e.code === 'permission-denied') return { denied: true }
    throw e
  }
  return { denied: false, items, more: cursor !== undefined }
}

/** A file's fresh one-time link (about a minute): a document's scan, or a cover sheet's PDF. */
export async function fileLink(fileId: string): Promise<string> {
  const res = await createDownloadUrl(fileId)
  if (res.status !== 200) throw new Error("The file's link could not be made")
  return res.data.url
}

/** What the screen says when a file can't be opened, by the refusal's status. */
export function openProblem(e: unknown): string {
  const status = e instanceof ApiError ? e.status : undefined
  if (status === 403) return "You don't have access to this file."
  if (status === 404) return "This file isn't available."
  if (status === 409 || status === 410) return 'The file is still being checked. Try again in a minute.'
  return "Couldn't open the file. Try again."
}

/** A new cover sheet for this patient, optionally for one category. */
export async function makeCoverSheet(patientId: string, category: DocumentCategory | undefined, idempotencyKey: string): Promise<CoverSheet> {
  const res = await createCoverSheet(patientId, category ? { category } : {}, { 'Idempotency-Key': idempotencyKey })
  if (res.status !== 201) throw new Error('The cover sheet could not be made')
  return res.data
}

/** The code as staff type it: upper case, without spaces or the hyphen. */
export function normalizeCode(typed: string): string {
  return typed.toUpperCase().replace(/[\s-]/g, '')
}

/** The code as printed, `K7PM-4XR7`. */
export function printedCode(code: string): string {
  const c = normalizeCode(code)
  return c.length === 8 ? `${c.slice(0, 4)}-${c.slice(4)}` : c
}

/** Eight characters from the sheet's alphabet (no 0, 1, I, L, O or U); the server checks the last one. */
export function codeProblem(typed: string): string | null {
  const c = normalizeCode(typed)
  if (c.length === 0) return 'Type the code from the cover sheet.'
  if (!/^[2-9A-HJKMNP-TV-Z]{8}$/.test(c)) return 'The code is 8 letters and numbers, as printed on the sheet (no 0, 1, I, L, O or U).'
  return null
}

export type LookUp = { ok: true; sheet: CoverSheet } | { ok: false; message: string }

/** Finds the sheet by its code; the refusals in words (422 check character, 404 not this clinic's). */
/** The look-up's one answer for every miss. */
export const NO_SHEET = 'No cover sheet found for this code. Check the code, or print a new sheet.'

export async function findCoverSheet(typed: string): Promise<LookUp> {
  try {
    const res = await lookUpCoverSheet({ code: normalizeCode(typed) })
    if (res.status === 200) return { ok: true, sheet: res.data }
    return { ok: false, message: "Couldn't look up the code. Try again." }
  } catch (e) {
    if (e instanceof ApiError && e.status === 422) return { ok: false, message: 'One character of the code is wrong. Check it against the sheet.' }
    // One fixed text for every miss, unknown code or a chart the user may not open, so it never hints a chart exists (Anand, 8141650270).
    if (e instanceof ApiError && (e.status === 404 || (e.status === 403 && e.code === 'break-glass-required'))) return { ok: false, message: NO_SHEET }
    if (e instanceof ApiError && e.status === 403) return { ok: false, message: "Your role can't file scans." }
    if (e instanceof ApiError && e.status === 429) return { ok: false, message: 'Too many look-ups. Wait a minute, then try again.' }
    return { ok: false, message: "Couldn't look up the code. Try again." }
  }
}

/** Whether this sheet can file into this chart, or why not. */
export function sheetProblem(sheet: CoverSheet, chartPatientId: string): string | null {
  if (sheet.status === 'used') return 'Already filed. Print a new sheet for the next document.'
  if (sheet.status === 'expired') return 'Expired. Print a new sheet.'
  if (sheet.patient.id !== chartPatientId) return "This sheet is for another patient. File it from that patient's chart."
  return null
}

/** A scan is a PDF or a photo, at most 20 MiB (Anand, 8140540026: the file service's MAX_DOCUMENT_BYTES). */
export const SCAN_TYPES = ['application/pdf', 'image/jpeg', 'image/png', 'image/tiff'] as const
export const SCAN_MAX_BYTES = 20 * 1024 * 1024

export function scanFileProblem(file: File): string | null {
  if (!(SCAN_TYPES as readonly string[]).includes(file.type)) return 'Choose a PDF, JPEG, PNG or TIFF file.'
  if (file.size === 0) return 'That file is empty. Choose the scan again.'
  if (file.size > SCAN_MAX_BYTES) return 'This file is larger than 20 MB. Scans can be up to 20 MB; scan fewer pages or at a lower resolution.'
  return null
}

/** Waits between filing attempts while the uploaded scan is checked: about 30 seconds in all. */
export const SCAN_WAITS_MS = [1000, 2000, 3000, 5000, 8000, 10000]

const pause = (ms: number) => new Promise<void>((resolve) => window.setTimeout(resolve, ms))

/** Uploads the scan as purpose `document` (the screen keeps the file ID while the same file is chosen). */
export function uploadScan(file: File, onStage: (s: UploadStage) => void): Promise<string> {
  return uploadFileFor('document', file, onStage)
}

/**
 * Whether the same Idempotency-Key may be sent again after this failure. Core stores every 4xx answer
 * and replays it for the same key, so after a refusal from the server the next try needs a new key;
 * only a network error or a 5xx (not stored) keeps it (Vimal's review of #863).
 */
export function keepsKey(e: unknown): boolean {
  return e instanceof ApiError && (e.networkError || e.status >= 500)
}

/**
 * Files an uploaded scan with the sheet. Until the upload's check ends the server answers
 * `422 file-not-ready`, which it stores for that key, so each try after a wait asks `newKey` for a
 * fresh one. `key` is the first try's key: the screen keeps it only across a network error or 5xx.
 */
export async function fileWithSheet(
  sheet: CoverSheet,
  fileId: string,
  details: { title?: string; documentDate?: string; category?: DocumentCategory },
  key: string,
  { waits = SCAN_WAITS_MS, newKey = () => crypto.randomUUID() }: { waits?: number[]; newKey?: () => string } = {},
): Promise<Document> {
  const body = {
    fileId,
    ...(details.title ? { title: details.title } : {}),
    ...(details.documentDate ? { documentDate: details.documentDate } : {}),
    ...(details.category ? { category: details.category } : {}),
  }
  let tryKey = key
  for (let attempt = 0; ; attempt++) {
    try {
      const res = await fileCoverSheetScan(sheet.id, body, { 'Idempotency-Key': tryKey })
      if (res.status === 201) return res.data
      throw new Error('The scan could not be filed')
    } catch (e) {
      const wait = waits[attempt]
      if (e instanceof ApiError && e.code === 'file-not-ready' && wait !== undefined) {
        await pause(wait)
        tryKey = newKey()
        continue
      }
      throw e
    }
  }
}

/** The categories a scan may be filed as (not after-visit-summary, which the server makes itself). */
export const FILING_CATEGORIES = (Object.keys(CATEGORY_LABEL) as DocumentCategory[]).filter((c) => c !== 'after-visit-summary')

/** What the screen says when filing failed. */
export function fileProblem(e: unknown): string {
  if (e instanceof ApiError && e.status === 413) return 'This file is larger than 20 MB. Scans can be up to 20 MB; scan fewer pages or at a lower resolution.'
  if (e instanceof ApiError && e.status === 409) return 'This sheet was already used. Print a new sheet for this document.'
  if (e instanceof ApiError && e.status === 403) return "You can't file to this chart."
  if (e instanceof ApiError && e.code === 'file-not-ready') return 'The scan is still being checked. Try again in a minute.'
  return "Couldn't file the scan. Try again."
}
