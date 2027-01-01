// SHRI_HEALTH: how an AI scan result compares with the radiology report, by fixed rules (D99, Vimal
// 30 Dec): never AI text. A thing is compared only when both sides state it plainly; what the report
// doesn't state reads "Not stated", so an unmarked row never stands for "not checked".
//
// PROVISIONAL, for the clinical advisors (with Q38): a volume differs when it is more than 6 mL and
// more than 20% away from the report's, a size when any direction is more than 1 cm and 20% away.

import type { ImagingAnalysis } from '../../src/api/generated/model'
import { agrees, type OutlineMeasures } from './outlineMeasures'
import { reportParts } from './reportText'
import type { ImagingReportRow } from './results'

export type Side = 'right' | 'left' | 'both'
/** `unclear`: no outline, or it lies on the midline; undefined: not read yet. */
export type OutlineSide = Side | 'unclear'

export const VOLUME_ML = 6
export const VOLUME_SHARE = 0.2

export const SIZE_CM = 1

export interface Row {
  label: string
  report: string
  ai: string
  differs: boolean
}

export interface Comparison {
  /** The radiology report's words beside the AI's, one row for each thing. */
  rows: Row[]
  /** What both state, in words: "side", "volume". */
  compared: string[]
  /** What this analysis can miss. */
  misses: string
  notAssessed: string
}

const NOT_STATED = 'Not stated'

interface Volume {
  name: string
  ai?: number
  /** The words the report's volume stands next to; unset: any volume in the report. */
  near?: RegExp
}

interface Rules {
  thing: string
  word: RegExp
  misses: string
  notAssessed: string
  side: boolean
  /** The outline's size stands beside the report's. */
  size: boolean
  volumes: (a: ImagingAnalysis) => Volume[]
  /** For a result that counts things instead of measuring a volume: how many it found. */
  count?: (a: ImagingAnalysis) => number | undefined
}

const RULES: Record<ImagingAnalysis['kind'], Rules> = {
  bleed: {
    thing: 'bleed',
    word: /\b(h(a)?emorrhag\w*|h(a)?ematoma\w*|bleed\w*|clots?|blood)\b/i,
    misses: 'thin bleeds can be missed',
    notAssessed: 'large vessel occlusion, midline shift, spread into the ventricles',
    side: true,
    size: true,
    volumes: (a) => [{ name: 'volume', ai: a.findings?.bleedVolumeMl }],
  },
  ischemic: {
    thing: 'stroke',
    word: /\b(infarct\w*|strokes?|isch(a)?emi\w*)\b/i,
    misses: 'small or very early strokes can be missed',
    notAssessed: 'large vessel occlusion, midline shift, bleeding',
    side: true,
    size: true,
    volumes: (a) => [{ name: 'volume', ai: a.findings?.lesionVolumeMl }],
  },
  perfusion: {
    thing: 'perfusion change',
    word: /\b(perfusion|core|penumbra|at[- ]risk)\b/i,
    misses: 'small areas can be missed',
    notAssessed: 'large vessel occlusion, midline shift, bleeding',
    side: false,
    size: false,
    volumes: (a) => [
      { name: 'core volume', ai: a.findings?.coreVolumeMl, near: /\bcore\b/i },
      { name: 'at-risk volume', ai: a.findings?.atRiskVolumeMl, near: /\b(at[- ]risk|penumbra)\b/i },
    ],
  },
  lung: {
    thing: 'lung nodule',
    // A nodule elsewhere on the scan is not a lung nodule.
    word: /(?<!\b(thyroid|adrenal|breast|liver|hepatic|renal|splenic)\s)\bnodul\w*/i,
    misses: 'number and sizes are not compared; small nodules can be missed, and sizes can measure too small',
    notAssessed: 'whether a nodule is cancer',
    side: false,
    size: false,
    volumes: () => [],
    count: (a) => a.findings?.noduleCount,
  },
}

const sentences = (text: string) => text.split(/(?<=[.;])\s+|\n+/).filter(Boolean)
/** "No hemorrhage" rules it out; "no new hemorrhage" and "no other hemorrhage" don't. */
const RULED_OUT = /\b(no|without|negative for)\b(?!\s+(new|other|additional|further|increase|change)\b)/i
/** "No fracture, and a right hematoma": what follows is a finding of its own. */
const NEW_CLAUSE = /(,|\band\b|\bbut\b)\s+(there|a|an|the|one|acute|large|small)\b/i

/** The sentences that describe the thing, without the ones that rule it out. */
function described(text: string, word: RegExp): { said: string[]; ruledOut: boolean } {
  const about = sentences(text).filter((s) => word.test(s))
  const said = about.filter((s) => {
    const no = RULED_OUT.exec(s)
    const at = s.search(word)
    return !no || no.index > at || NEW_CLAUSE.test(s.slice(no.index, at))
  })
  return { said, ruledOut: about.length > 0 && said.length === 0 && about.some((s) => RULED_OUT.test(s)) }
}

/** The one side a report names; undefined when it names none, or puts it in the middle. */
export function sideIn(texts: string[]): Side | undefined {
  const all = texts.join(' ')
  if (/\bmidline\b(?!\s+shift)/i.test(all)) return undefined
  if (/\b(both|bilateral\w*)\b/i.test(all)) return 'both'
  const right = /\bright\b/i.test(all)
  const left = /\bleft\b/i.test(all)
  if (right && left) return undefined
  return right ? 'right' : left ? 'left' : undefined
}

/** The one volume a report states in mL; undefined when it states none, or several that disagree. */
export function volumeIn(texts: string[], near?: RegExp): number | undefined {
  const found = new Set<number>()
  for (const t of texts) {
    for (const part of near ? t.split(/[,;]|\band\b/i) : [t]) {
      if (near && !near.test(part)) continue
      for (const m of part.matchAll(/(\d+(?:\.\d+)?)\s*(?:mL|ml|cc|cm³|cm3)\b(?!\s*\/)/g)) found.add(Number(m[1]))
    }
  }
  return found.size === 1 ? [...found][0] : undefined
}

const sizes = (dims: string[], unit: string) => dims.map((d) => Number(d) / (unit.toLowerCase() === 'mm' ? 10 : 1))
const N = '(\\d+(?:\\.\\d+)?)'
const SIZE = new RegExp(`${N}\\s*(?:cm|mm)?\\s*[x×]\\s*${N}(?:\\s*(?:cm|mm)?\\s*[x×]\\s*${N})?\\s*(cm|mm)\\b`, 'gi')
const HEIGHT = new RegExp(`${N}\\s*(cm|mm)\\s*(?:craniocaudal\\w*|cranio-caudal\\w*|top to bottom|in height|tall)`, 'i')

/** The one size a report states, in cm, two or three directions; undefined when it states none or several. */
export function sizeIn(texts: string[]): number[] | undefined {
  const found = new Map<string, number[]>()
  for (const t of texts) {
    for (const m of t.matchAll(SIZE)) {
      const size = sizes([m[1]!, m[2]!, ...(m[3] ? [m[3]] : [])], m[4]!)
      // "5.4 × 3.3 cm in the axial plane and 6.0 cm craniocaudal": the third direction in its own words.
      const height = size.length === 2 ? HEIGHT.exec(t) : null
      if (height) size.push(...sizes([height[1]!], height[2]!))
      found.set(size.join(), size)
    }
  }
  return found.size === 1 ? [...found.values()][0] : undefined
}

export const volumeDiffers = (ai: number, report: number) => Math.abs(ai - report) > VOLUME_ML && Math.abs(ai - report) > VOLUME_SHARE * Math.max(ai, report)

/** Longest with longest, whatever order the report gives them in; two directions are the slice's own. */
export function sizeDiffers(ai: readonly [number, number, number], report: readonly number[]): boolean {
  const down = (a: readonly number[]) => [...a].sort((x, y) => y - x)
  const mine = down(report.length === 2 ? ai.slice(0, 2) : ai)
  return down(report).some((r, i) => Math.abs(r - mine[i]!) > SIZE_CM && Math.abs(r - mine[i]!) > VOLUME_SHARE * Math.max(r, mine[i]!))
}

export const ml = (n: number) => `${Number(n.toFixed(1))} mL`
export const cm = (dims: readonly number[]) => `${dims.map((d) => (dims.every(Number.isInteger) ? d : d.toFixed(1))).join(' × ')} cm`
export const SIDE_WORD: Record<OutlineSide, string> = { right: 'Right', left: 'Left', both: 'Both sides', unclear: 'Not clear' }
const upper = (s: string) => s[0]!.toUpperCase() + s.slice(1)

export function compareWithReport(a: ImagingAnalysis, report: Pick<ImagingReportRow, 'text' | 'impression'>, outline: OutlineSide | undefined, size?: OutlineMeasures['sizeCm']): Comparison {
  const rules = RULES[a.kind]
  const parts = reportParts(report.text)
  const impression = report.impression ?? parts.Impression ?? ''
  const { said: first, ruledOut } = described(impression, rules.word)
  // Often only the findings say "No pulmonary nodule.", with an impression like "Lung-RADS 1: negative."
  const { said: more, ruledOut: ruledOutBelow } = described(parts.Findings ?? '', rules.word)
  const out: Comparison = { rows: [], compared: [], misses: rules.misses, notAssessed: rules.notAssessed }
  const row = (label: string, theirs: string | undefined, ai: string | undefined, differs: boolean) => {
    out.rows.push({ label: upper(label), report: theirs ?? NOT_STATED, ai: ai ?? 'Not measured', differs: theirs !== undefined && ai !== undefined && differs })
    if (theirs !== undefined && ai !== undefined) out.compared.push(label)
  }
  const volumes = rules.volumes(a).filter((v): v is Volume & { ai: number } => v.ai !== undefined)
  const count = rules.count?.(a)
  const marked = volumes.some((v) => v.ai > 0) || (count ?? 0) > 0
  const known = volumes.length > 0 || count !== undefined
  const describes = first.length + more.length > 0
  const none = !describes && (ruledOut || ruledOutBelow)

  // Whether there is one at all: its own row when that is all there is to compare, or the two disagree.
  if (rules.count || none || (describes && known && !marked)) {
    const ai = !known ? undefined : !marked ? 'None outlined' : count === undefined ? 'Outlined' : `${count} outlined`
    row(rules.thing, describes ? 'Described' : none ? 'None described' : undefined, ai, describes !== marked)
  }
  if (rules.count || none || !marked) return out

  const said = [...first, ...more]
  if (rules.side) {
    const theirs = sideIn(first) ?? sideIn(said)
    // Unclear on the outline is no difference: nothing was compared.
    const clear = outline !== undefined && outline !== 'unclear'
    out.rows.push({ label: 'Side', report: theirs ? SIDE_WORD[theirs] : NOT_STATED, ai: outline ? SIDE_WORD[outline] : 'Measuring…', differs: clear && theirs !== undefined && theirs !== outline })
    if (clear && theirs) out.compared.push('side')
  }
  // The volume and size may stand in a sentence of their own: "It is irregular; measured volume 38 mL."
  const own = (word: RegExp) => sentences(`${impression}\n${parts.Findings ?? ''}`).filter((s) => word.test(s) && !/\bventric/i.test(s))
  for (const v of volumes) {
    const theirs = volumeIn(said, v.near) ?? (v.near ? undefined : volumeIn(own(/\bvolume\b/i)))
    row(v.name, theirs === undefined ? undefined : ml(theirs), ml(v.ai), theirs !== undefined && volumeDiffers(v.ai, theirs))
  }
  if (rules.size) {
    const theirs = sizeIn(said) ?? sizeIn(own(/\b(measur\w*|size)\b/i))
    row('size', theirs && cm(theirs), size && cm(size), theirs !== undefined && size !== undefined && sizeDiffers(size, theirs))
  }
  return out
}

const list = (words: string[]) => (words.length < 2 ? words.join('') : `${words.slice(0, -1).join(', ')} and ${words.at(-1)}`)

/** "Compared: side, volume and size only; thin bleeds can be missed. Not assessed: …" */
export function comparedLine(c: Comparison): string {
  const what = c.compared.map((w) => (/nodule|bleed$|stroke$|change$/.test(w) ? `whether there is a ${w}` : w))
  return `${what.length > 0 ? `Compared: ${list(what)} only` : 'Nothing could be compared'}; ${c.misses}. Not assessed: ${c.notAssessed}.`
}

// ---- The card's own words -------------------------------------------------------------------------

const round = (n: number) => String(Math.round(n))
const ON: Record<OutlineSide, string | undefined> = { right: 'Right side', left: 'Left side', both: 'Both sides', unclear: undefined }
const DETECTED = { bleed: 'Bleed detected', ischemic: 'Ischemic lesion detected', perfusion: 'Perfusion change detected' }
const NOTHING = { bleed: ['No bleed outlined', 'a bleed'], ischemic: ['No ischemic lesion outlined', 'a stroke'], perfusion: ['No perfusion change outlined', 'a perfusion change'] } as const

export interface Told {
  /** "Bleed detected · Right side · 37.5 mL", in parts. */
  headline: string[]
  /** The summary's fixed sentences, each from a measured value. */
  summary: string[]
  tiles: { key: string; label: string; value: string; note?: string }[]
  /** The outline is worth measuring for this result. */
  outlined: boolean
}

/** What the card says, from the stored result and what was measured on its outline. Undefined: no values. */
export function tell(a: ImagingAnalysis, side: OutlineSide | undefined, m: OutlineMeasures | undefined): Told | undefined {
  const f = a.findings
  if (!f) return undefined
  if (a.kind === 'lung') {
    if (f.noduleCount === undefined) return undefined
    if (f.noduleCount === 0) return { headline: ['No nodule outlined'], summary: ['The model outlined nothing. This does not mean there are no nodules.'], tiles: [], outlined: false }
    const [big, ...others] = f.nodules ?? []
    const one = f.noduleCount === 1
    return {
      headline: [`${f.noduleCount} lung ${one ? 'nodule' : 'nodules'} detected`, ...(big ? [`${one ? '' : 'Largest '}${round(big.diameterMm)} mm`] : [])],
      summary: [
        `The AI outlined ${one ? 'one nodule' : `${f.noduleCount} nodules`} on this scan.`,
        ...(big ? [`${one ? 'It' : 'The largest'} is ${round(big.diameterMm)} mm across at its longest and ${ml(big.volumeMl)} in volume.`] : []),
        ...(others.length > 0 ? [`The ${others.length === 1 ? 'other is' : `next ${others.length} are`} ${list(others.map((n) => `${round(n.diameterMm)} mm`))} across.`] : []),
        ...(big && f.noduleCount > others.length + 1 ? [`The largest ${others.length + 1} of ${f.noduleCount} are listed.`] : []),
      ],
      tiles: [
        { key: 'count', label: 'Nodules', value: String(f.noduleCount) },
        ...(big ? [{ key: 'long', label: one ? 'Longest' : 'Largest', value: `${round(big.diameterMm)} mm` }, { key: 'volume', label: one ? 'Volume' : 'Its volume', value: ml(big.volumeMl) }] : []),
        ...(m ? [{ key: 'slice', label: 'Largest slice', value: String(m.largestSlice + 1) }] : []),
      ],
      outlined: true,
    }
  }
  if (a.kind === 'perfusion') {
    const core = f.coreVolumeMl
    const risk = f.atRiskVolumeMl
    if (core === undefined || risk === undefined) return undefined
    if (core === 0 && risk === 0) return nothing('perfusion')
    return {
      headline: [DETECTED.perfusion, `Core ${ml(core)}`, `At risk ${ml(risk)}`],
      summary: [`The AI measured a core of ${ml(core)} and an at-risk area of ${ml(risk)} on this scan.`],
      tiles: [{ key: 'core', label: 'Core volume', value: ml(core) }, { key: 'risk', label: 'At-risk volume', value: ml(risk) }],
      outlined: false,
    }
  }
  const volume = a.kind === 'bleed' ? f.bleedVolumeMl : f.lesionVolumeMl
  if (volume === undefined) return undefined
  if (volume === 0) return nothing(a.kind)
  const where = side && ON[side]
  const thing = a.kind === 'bleed' ? 'a bleed' : 'an ischemic lesion'
  const right = m?.rightShare === undefined ? undefined : Math.round(m.rightShare * 100)
  return {
    headline: [DETECTED[a.kind], ...(where ? [where] : []), ml(volume)],
    summary: !m
      ? [`The AI outlined ${thing} of ${ml(volume)}.`]
      : [
          `The AI outlined ${thing} of ${ml(volume)} in ${m.areas === 1 ? 'one area' : `${m.areas} separate areas`}.`,
          ...(m.areas > 1 || m.sizeCm ? [`The largest ${[m.areas > 1 && `holds ${ml(m.largestMl)}`, m.sizeCm && `measures ${cm(m.sizeCm)} (length × width × height)`].filter(Boolean).join(', ').replace(/, (?=[^,]*$)/, ' and ')}.`.replace(/^The largest/, m.areas === 1 ? 'It' : 'The largest')] : []),
          ...(right === undefined ? [] : [right === 100 || right === 0 ? `All of it is on the ${right ? 'right' : 'left'} side.` : `${right}% of the volume is on the right side and ${100 - right}% on the left.`]),
          `The outline spans ${m.slices} of the scan's ${m.of} slices and is largest on slice ${m.largestSlice + 1}.`,
          ...(m.densityHu !== undefined ? [`${m.areas === 1 ? 'Its mean density' : 'The mean density of the largest area'} is ${round(m.densityHu)} HU.`] : []),
          ...(m.specks > 0 ? [`${m.specks === 1 ? 'One speck' : `${m.specks} specks`} under 0.1 mL ${m.specks === 1 ? 'is' : 'are'} in the volume but not counted as areas.`] : []),
        ],
    tiles: [
      { key: 'volume', label: 'Volume', value: ml(volume) },
      ...(side ? [{ key: 'side', label: 'Side', value: SIDE_WORD[side] }] : []),
      ...(m
        ? [
            { key: 'areas', label: 'Separate areas', value: String(m.areas) },
            ...(m.densityHu !== undefined ? [{ key: 'density', label: m.areas === 1 ? 'Mean density' : 'Density, largest area', value: `${round(m.densityHu)} HU` }] : []),
            ...(m.sizeCm ? [{ key: 'size', label: m.areas === 1 ? 'Size' : 'Size, largest area', value: cm(m.sizeCm) }] : []),
            { key: 'slices', label: 'Slices', value: `${m.slices} of ${m.of}` },
            { key: 'slice', label: 'Largest slice', value: String(m.largestSlice + 1) },
          ]
        : []),
    ],
    outlined: true,
  }
}

const nothing = (kind: keyof typeof NOTHING): Told => ({ headline: [NOTHING[kind][0]], summary: [`The AI outlined nothing. This does not mean there isn't ${NOTHING[kind][1]}.`], tiles: [], outlined: false })

/**
 * What was measured, only when it is of this result: the outline has to add up to the stored volume.
 * A lung result lists its nodules, so it is checked only when it lists all of them.
 */
export function checked(a: ImagingAnalysis | undefined, m: OutlineMeasures | 'failed'): OutlineMeasures | 'failed' {
  const f = a?.findings
  if (m === 'failed' || !f) return 'failed'
  if (a.kind === 'lung') return f.nodules && f.nodules.length === f.noduleCount && agrees(m.volumeMl, f.nodules.reduce((n, x) => n + x.volumeMl, 0)) ? m : 'failed'
  const stored = a.kind === 'bleed' ? f.bleedVolumeMl : a.kind === 'ischemic' ? f.lesionVolumeMl : undefined
  return stored !== undefined && agrees(m.volumeMl, stored) ? m : 'failed'
}
