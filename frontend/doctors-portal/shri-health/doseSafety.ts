/**
 * Dose checks before signing (Vimal's live test, 28 Dec: a dose saved as "300—", and nothing said
 * that a quantity didn't match its directions). Fixed rules in code, never AI (D99): the dose against
 * the drug's strength as RxNorm writes it in the name, and the quantity against dose × times a day ×
 * days. They warn; the prescriber decides. Anything a rule can't read (a combination's strength, an
 * inhaler, "as directed", an as-needed medicine) is left alone rather than guessed.
 *
 * MAX_UNITS and the half-tablet rule are for the clinical advisors to confirm.
 */

export interface DoseLine {
  drug: string
  dose: string
  /** "once daily", "every 12 hours"… without the route. */
  frequency: string
  durationDays: number
  quantity?: string
  quantityUnit?: string
}

/** More tablets or capsules than this in one dose is worth a second look (a slipped zero, say). */
export const MAX_UNITS = 4

/** A line with no dose yet: the screen's "—" on its own. Nothing is ever taken out of a typed dose: "5—10 mg" is a range. */
export const noDose = (dose: string) => ['', '—'].includes(dose.trim())

/** A dose saved with the screen's old placeholder still in it ("300—"): it must be written again before signing. */
export const strayDash = (dose: string) => !noDose(dose) && /^\s*—|—\s*$/.test(dose)
export const STRAY_DASH_GAP = 'The dose has a stray “—” in it. Write the dose again, for example 500 mg.'

const MASS: Record<string, number> = { mcg: 0.001, ug: 0.001, mg: 1, g: 1000 }
const COUNT = /^(tablet|tab|capsule|cap|ml)s?$/
const SOLID = /\b(tablet|capsule)s?\b/i

type Amount = { value: number; unit: string }

/** "1000", "1,000" or "2.5"; a comma anywhere else ("2,5") is not guessed at. */
const numberOf = (raw: string) => (/^(\d{1,3}(,\d{3})+|\d+)?(\.\d+)?$/.test(raw) ? Number(raw.replace(/,/g, '')) : Number.NaN)

const round = (n: number) => Math.round(n * 1000) / 1000
/** The singular dispensing word: "tabs" → "tablet", "ML" → "ml"; anything else unchanged. */
function countUnit(raw: string): string {
  const m = raw.trim().toLowerCase().match(COUNT)?.[1]
  return m === 'tab' ? 'tablet' : m === 'cap' ? 'capsule' : (m ?? raw.trim().toLowerCase())
}
const words = (n: number, unit: string) => (unit === 'ml' ? `${round(n)} mL` : `${round(n)} ${unit}${round(n) === 1 ? '' : 's'}`)

/** One ingredient's strength from the drug's name: "500 MG" or "50 MG/ML"; undefined when there are several or none. */
function strengthOf(drug: string): (Amount & { per?: string }) | undefined {
  const found = [...drug.matchAll(/(\d[\d,]*(?:\.\d+)?)\s*(MCG|MG|G|UNT|UNITS?)\b(?:\s*\/\s*(?:(\d+(?:\.\d+)?)\s*)?([A-Z]+))?/gi)]
  if (found.length !== 1) return undefined
  const [, value, unit, perValue, per] = found[0]
  const u = /^un/i.test(unit) ? 'unit' : unit.toLowerCase()
  const n = numberOf(value) / Number(perValue ?? 1)
  if (!(n > 0)) return undefined
  return { value: n, unit: u, per: per?.toLowerCase() }
}

/** "500 mg", "1 tablet", "10 mL"; undefined for a range, words, or anything else. */
function amountOf(dose: string): Amount | undefined {
  const m = dose.trim().match(/^(\d[\d,]*(?:\.\d+)?|\.\d+)\s*([a-zµ]+)$/i)
  const value = m ? numberOf(m[1]) : Number.NaN
  if (!m || !(value > 0)) return undefined
  const unit = m[2].toLowerCase().replace('µg', 'mcg')
  return { value, unit: /^(u|units?|unt|iu)$/.test(unit) ? 'unit' : countUnit(unit) }
}

/** How many tablets, capsules or mL one dose is; undefined when it can't be told. */
export function unitsPerDose(line: DoseLine): Amount | undefined {
  const dose = amountOf(line.dose)
  if (!dose) return undefined
  if (COUNT.test(dose.unit)) return dose
  const strength = strengthOf(line.drug)
  if (!strength || !(strength.value > 0)) return undefined
  const [a, b] = [MASS[dose.unit], MASS[strength.unit]]
  const ratio = a && b ? (dose.value * a) / (strength.value * b) : dose.unit === strength.unit ? dose.value / strength.value : undefined
  if (ratio === undefined) return undefined
  if (strength.per === 'ml') return { value: ratio, unit: 'ml' }
  const solid = line.drug.match(SOLID)?.[1].toLowerCase()
  return !strength.per && solid ? { value: ratio, unit: solid } : undefined
}

/** Doses in a day; undefined for "as prescribed", as needed, or words it doesn't know. */
export function timesPerDay(frequency: string): number | undefined {
  const f = frequency.toLowerCase()
  if (/as (needed|required)|\bprn\b/.test(f)) return undefined
  const hours = f.match(/every (\d+) hours?/)
  if (hours) return 24 / Number(hours[1])
  if (/week|month|other day/.test(f)) return undefined
  if (/four times/.test(f)) return 4
  if (/three times/.test(f)) return 3
  if (/twice/.test(f)) return 2
  return /once|daily|every day|at bedtime|every (morning|evening|night)/.test(f) ? 1 : undefined
}

/** What to look at again before signing, in plain words. Empty: nothing found. */
export function doseWarnings(line: DoseLine): string[] {
  const out: string[] = []
  const typed = line.dose.trim()
  if (noDose(typed)) return out
  if (/^[\d.,]+$/.test(typed)) out.push(`The dose is "${typed}" with no unit. Add one, such as mg or tablets.`)
  const per = unitsPerDose(line)
  if (!per) return out
  const strength = strengthOf(line.drug)
  const solid = per.unit === 'tablet' || per.unit === 'capsule'
  // Half a tablet can be given; half a capsule, or half of a slow-release tablet, can't.
  const whole = per.unit === 'capsule' || /extended release|delayed release|\b(ER|XR|SR|DR)\b/.test(line.drug.replace(/extended release/i, 'ER').replace(/delayed release/i, 'DR'))
  const step = whole ? 1 : 0.5
  const steps = per.value / step
  if (solid && Math.abs(steps - Math.round(steps)) > 0.001) {
    const each = strength ? ` This drug comes as ${round(strength.value)} ${strength.unit} ${per.unit}s.` : ''
    out.push(`A dose of ${typed} is ${words(per.value, per.unit)}, which can’t be given.${each}`)
  } else if (solid && per.value > MAX_UNITS) {
    out.push(`A dose of ${typed} is ${words(per.value, per.unit)} at a time. Check the dose and the strength.`)
  }
  const times = timesPerDay(line.frequency)
  const quantity = Number(line.quantity)
  if (times !== undefined && line.durationDays > 0 && quantity > 0 && countUnit(line.quantityUnit ?? '') === per.unit) {
    const needed = per.value * times * line.durationDays
    // Tablets are dispensed whole: half a tablet for 7 days is 4, not a mismatch with 3.5.
    if (Math.abs(needed - quantity) > 0.01 && !(solid && quantity === Math.ceil(needed - 0.001))) {
      out.push(`The quantity is ${words(quantity, per.unit)}, but ${typed} ${line.frequency} for ${line.durationDays} days needs ${words(needed, per.unit)}.`)
    }
  }
  return out
}
