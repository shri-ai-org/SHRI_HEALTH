/**
 * The directions a prescription carries (the contract's one `dosageText`), written in the words a
 * U.S. label uses, "Take 1 capsule by mouth three times daily for 10 days", and read back into the
 * boxes they came from. Fixed rules in code, never AI (D99). A text is only read back when writing it
 * again gives exactly the same text, so nobody else's directions are ever guessed at or changed.
 */
import { noDose, unitsPerDose, timesPerDay, type DoseLine } from './doseSafety'

/** Each route a line offers: the verb the label starts with, and the words after the dose. */
export const ROUTES: Record<string, { verb: string; words: string }> = {
  Oral: { verb: 'Take', words: 'by mouth' },
  Sublingual: { verb: 'Dissolve', words: 'under the tongue' },
  Inhaled: { verb: 'Inhale', words: 'by mouth' },
  Nasal: { verb: 'Use', words: 'in the nose' },
  Topical: { verb: 'Apply', words: 'to the skin' },
  Eye: { verb: 'Put', words: 'in the eye' },
  Ear: { verb: 'Put', words: 'in the ear' },
  Subcutaneous: { verb: 'Inject', words: 'under the skin' },
  Intramuscular: { verb: 'Inject', words: 'into a muscle' },
  IV: { verb: 'Give', words: 'into a vein' },
  Rectal: { verb: 'Insert', words: 'into the rectum' },
  Vaginal: { verb: 'Insert', words: 'into the vagina' },
}

/** How often, in the words the directions use. The as-needed ones also need a 24-hour maximum. */
export const FREQUENCIES = ['once daily', 'twice daily', 'three times daily', 'four times daily', 'every 4 hours', 'every 6 hours', 'every 8 hours', 'every 12 hours', 'at bedtime', 'once weekly']
export const AS_NEEDED = ['once daily as needed', 'every 4 hours as needed', 'every 6 hours as needed', 'every 8 hours as needed', 'every 12 hours as needed']

/** The route RxNorm's dose form names; '' when the name doesn't say (an injection, say), so the prescriber chooses. */
export function routeOf(drug: string): string {
  const d = drug.toLowerCase()
  if (/sublingual/.test(d)) return 'Sublingual'
  if (/ophthalmic/.test(d)) return 'Eye'
  if (/\botic\b/.test(d)) return 'Ear'
  if (/\bnasal\b/.test(d)) return 'Nasal'
  if (/inhal/.test(d)) return 'Inhaled'
  if (/vaginal/.test(d)) return 'Vaginal'
  if (/rectal/.test(d)) return 'Rectal'
  if (/topical|transdermal|\b(cream|ointment|lotion|shampoo)\b/.test(d)) return 'Topical'
  if (/inject|syringe|cartridge|vial/.test(d)) return /insulin|pen injector/.test(d) ? 'Subcutaneous' : ''
  return /\boral\b|tablet|capsule|chewable/.test(d) ? 'Oral' : ''
}

export interface Directions {
  dose: string
  route: string
  frequency: string
  /** 0: not said. */
  durationDays: number
  refills: number
  /** The most in 24 hours, for an as-needed medicine. */
  maxDaily?: string
  /** What the prescriber adds after the directions, "Take with food". */
  extra?: string
}

/** Taken as needed: only these carry a 24-hour maximum. */
export const asNeeded = (frequency: string) => /as (required|needed)/i.test(frequency)

/** The directions as the label says them; undefined until the dose, route and frequency are stated. */
export function writeDirections(d: Directions): string | undefined {
  const route = ROUTES[d.route]
  const dose = d.dose.trim()
  const frequency = d.frequency.trim()
  if (!route || noDose(dose) || frequency === '' || frequency === 'as prescribed') return undefined
  // A maximum typed before the frequency changed to a regular one isn't part of what is taken now.
  const max = asNeeded(frequency) ? d.maxDaily?.trim() : undefined
  // With refills the medicine goes on past one supply, so the label doesn't tell the patient to stop.
  const days = d.durationDays > 0 && !(d.refills > 0) ? ` for ${d.durationDays} ${d.durationDays === 1 ? 'day' : 'days'}` : ''
  const extra = d.extra?.trim()
  return `${route.verb} ${dose} ${route.words} ${frequency}${max ? `, no more than ${max} in 24 hours` : ''}${days}${extra ? `. ${extra}` : ''}`
}

/** Directions this screen wrote, back in their boxes; undefined for any other text. */
export function readDirections(text: string | undefined, saved: { days: number; refills: number }): Directions | undefined {
  if (!text) return undefined
  const known = [...AS_NEEDED, ...FREQUENCIES].join('|')
  for (const [route, { verb, words }] of Object.entries(ROUTES)) {
    const m = text.match(new RegExp(`^${verb} (.+?) ${words} (${known})(?:, no more than (.+?) in 24 hours)?(?: for \\d+ days?)?(?:\\. ([\\s\\S]+))?$`))
    if (!m) continue
    const d: Directions = { dose: m[1], route, frequency: m[2], durationDays: saved.days, refills: saved.refills, maxDaily: m[3], extra: m[4] }
    if (writeDirections(d) === text) return d
  }
  return undefined
}

/**
 * How much to dispense: dose × times a day × days, in tablets, capsules or mL. Undefined when the
 * rules can't tell (as needed, once weekly, a cream), so the prescriber types it.
 */
export function quantityFor(line: DoseLine): { value: string; unit: string } | undefined {
  const per = unitsPerDose(line)
  const times = timesPerDay(line.frequency)
  if (!per || times === undefined || !(line.durationDays > 0)) return undefined
  const total = Math.round(per.value * times * line.durationDays * 1000) / 1000
  // Tablets and capsules are dispensed whole; half a tablet for 7 days is 4 tablets.
  return { value: String(per.unit === 'ml' ? total : Math.ceil(total - 0.001)), unit: per.unit === 'ml' ? 'mL' : per.unit }
}

/** A basket line's directions as they are saved. `replacing`: its instructions are someone else's text that these replace. */
export const directionsOf = (l: { dose: string; route: string; frequency: string; durationDays: number; refills: number; maxDaily?: string; instructions?: string }, replacing = false) =>
  writeDirections({ dose: l.dose, route: l.route, frequency: l.frequency, durationDays: l.durationDays, refills: l.refills, maxDaily: l.maxDaily, extra: replacing ? undefined : l.instructions })
