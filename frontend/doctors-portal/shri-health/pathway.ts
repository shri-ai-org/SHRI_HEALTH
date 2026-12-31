// SHRI_HEALTH: how an AI scan result compares with the radiology report, by fixed rules (D99, Vimal
// 30 Dec): never AI text. A thing is compared only when both sides state it plainly; what can't be
// compared is named, so "no differences" never stands for "not checked".
//
// PROVISIONAL, for the clinical advisors (with Q38): a volume differs when it is more than 6 mL and
// more than 20% away from the report's.

import type { ImagingAnalysis } from '../../src/api/generated/model'
import { reportParts } from './reportText'
import type { ImagingReportRow } from './results'

export type Side = 'right' | 'left' | 'both'
/** `unclear`: no outline, or it lies on the midline; undefined: not read yet. */
export type OutlineSide = Side | 'unclear'

export const VOLUME_ML = 6
export const VOLUME_SHARE = 0.2

export interface Comparison {
  differences: string[]
  /** What both state, in words: "bleed side", "bleed volume". */
  compared: string[]
  notCompared: string[]
  /** What this analysis can miss. */
  misses: string
}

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
  side: boolean
  volumes: (a: ImagingAnalysis) => Volume[]
  /** For a result that counts things instead of measuring a volume: how many it found. */
  count?: (a: ImagingAnalysis) => number | undefined
}

const RULES: Record<ImagingAnalysis['kind'], Rules> = {
  bleed: {
    thing: 'bleed',
    word: /\b(h(a)?emorrhag\w*|h(a)?ematoma\w*|bleed\w*|clots?|blood)\b/i,
    misses: 'thin bleeds can be missed',
    side: true,
    volumes: (a) => [{ name: 'bleed volume', ai: a.findings?.bleedVolumeMl }],
  },
  ischemic: {
    thing: 'stroke',
    word: /\b(infarct\w*|strokes?|isch(a)?emi\w*)\b/i,
    misses: 'small or very early strokes can be missed',
    side: true,
    volumes: (a) => [{ name: 'stroke volume', ai: a.findings?.lesionVolumeMl }],
  },
  perfusion: {
    thing: 'perfusion change',
    word: /\b(perfusion|core|penumbra|at[- ]risk)\b/i,
    misses: 'small areas can be missed',
    side: false,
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
    side: false,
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

export const volumeDiffers = (ai: number, report: number) => Math.abs(ai - report) > VOLUME_ML && Math.abs(ai - report) > VOLUME_SHARE * Math.max(ai, report)

const ml = (n: number) => `${Number(n.toFixed(1))} mL`
const WHERE: Record<Side, string> = { right: 'on the right', left: 'on the left', both: 'on both sides' }

export function compareWithReport(a: ImagingAnalysis, report: Pick<ImagingReportRow, 'text' | 'impression'>, outline: OutlineSide): Comparison {
  const rules = RULES[a.kind]
  const parts = reportParts(report.text)
  const impression = report.impression ?? parts.Impression ?? ''
  const { said: first, ruledOut } = described(impression, rules.word)
  // Often only the findings say "No pulmonary nodule.", with an impression like "Lung-RADS 1: negative."
  const { said: more, ruledOut: ruledOutBelow } = described(parts.Findings ?? '', rules.word)
  const out: Comparison = { differences: [], compared: [], notCompared: [], misses: rules.misses }
  const volumes = rules.volumes(a).filter((v): v is Volume & { ai: number } => v.ai !== undefined)
  const count = rules.count?.(a)
  const marked = volumes.some((v) => v.ai > 0) || (count ?? 0) > 0
  if (rules.count && count === undefined) {
    out.notCompared.push(`the AI gives no number of ${rules.thing}s`)
    return out
  }

  if ((ruledOut || ruledOutBelow) && first.length + more.length === 0) {
    out.compared.push(`whether there is a ${rules.thing}`)
    if (marked) out.differences.push(`The report describes no ${rules.thing}; the AI outlined ${count === undefined ? volumes.filter((v) => v.ai > 0).map((v) => ml(v.ai)).join(' and ') : count}.`)
    return out
  }
  if (first.length + more.length === 0) {
    out.notCompared.push(`the report doesn't mention a ${rules.thing}`)
    return out
  }
  if ((volumes.length > 0 || count !== undefined) && !marked) {
    out.compared.push(`whether there is a ${rules.thing}`)
    out.differences.push(`The report describes a ${rules.thing}; the AI outlined none.`)
    return out
  }

  if (count !== undefined) out.compared.push(`whether there is a ${rules.thing}`)
  if (rules.side) {
    const theirs = sideIn(first) ?? sideIn([...first, ...more])
    if (!theirs) out.notCompared.push(`the report doesn't give one side`)
    else if (outline === 'unclear') out.notCompared.push(`the outline's side isn't clear`)
    else {
      out.compared.push(`${rules.thing} side`)
      if (theirs !== outline) out.differences.push(`Side: ${WHERE[theirs]} in the report, ${WHERE[outline]} in the AI outline.`)
    }
  }
  for (const v of volumes) {
    // The volume may stand in a sentence of its own: "It is irregular; measured volume 38 mL."
    const theirs = volumeIn([...first, ...more], v.near) ?? (v.near ? undefined : volumeIn(sentences(`${impression}\n${parts.Findings ?? ''}`).filter((s) => /\bvolume\b/i.test(s) && !/\bventric/i.test(s))))
    if (theirs === undefined) out.notCompared.push(`the report gives no single ${v.name}`)
    else {
      out.compared.push(v.name)
      if (volumeDiffers(v.ai, theirs)) out.differences.push(`${v.name[0]!.toUpperCase()}${v.name.slice(1)}: ${ml(theirs)} in the report, ${ml(v.ai)} by the AI.`)
    }
  }
  return out
}

const list = (words: string[]) => (words.length < 2 ? words.join('') : `${words.slice(0, -1).join(', ')} and ${words.at(-1)}`)

/** "Compared: bleed side and volume only; thin bleeds can be missed." */
export function comparedLine(c: Comparison): string {
  const [side, volume] = c.compared
  const what = c.compared.length === 2 && side?.endsWith(' side') && volume === side.replace(/side$/, 'volume') ? `${side} and volume` : list(c.compared)
  return [c.compared.length > 0 ? `Compared: ${what} only` : 'Nothing could be compared', ...c.notCompared, c.misses].join('; ') + '.'
}
