// SHRI_HEALTH: an imaging report's plain text as its parts (`ImagingReport.text`: each part starts on
// a new line with its heading and a colon). Text with no headings is kept whole as the findings, so
// nothing written in a report is ever left out.

export const REPORT_PARTS = ['Indication', 'Technique', 'Comparison', 'Findings', 'Critical result', 'Impression'] as const
export type ReportPart = (typeof REPORT_PARTS)[number]

const HEADING = new RegExp(`^\\s*(${REPORT_PARTS.join('|')})\\s*:\\s*`, 'i')
const nameOf = (heading: string) => REPORT_PARTS.find((p) => p.toLowerCase() === heading.toLowerCase())!

export function reportParts(text: string | undefined): Partial<Record<ReportPart, string>> {
  const parts: Partial<Record<ReportPart, string>> = {}
  let at: ReportPart = 'Findings'
  for (const line of (text ?? '').split('\n')) {
    const found = HEADING.exec(line)
    if (found) at = nameOf(found[1]!)
    const words = (found ? line.slice(found[0].length) : line).trimEnd()
    // The same heading twice (two findings paragraphs) reads on, never over the first.
    parts[at] = parts[at] === undefined ? words : `${parts[at]}\n${words}`
  }
  for (const p of REPORT_PARTS) {
    const words = parts[p]?.trim()
    if (words) parts[p] = words[0]!.toUpperCase() + words.slice(1)
    else delete parts[p]
  }
  return parts
}

/**
 * The impression's points, without their own numbers. Points on one line are split only where the
 * numbers run on from 1 ("1. … 2. …"), so a sentence ending in a number stays whole.
 */
export function impressionPoints(impression: string | undefined): string[] {
  const points: string[] = []
  for (const line of (impression ?? '').split(/\n+/)) {
    let rest = line.trim()
    const numbered = /^(\d{1,2})[.)]\s+(?=\S)/.exec(rest)
    if (numbered) {
      rest = rest.slice(numbered[0].length)
      for (let next = Number(numbered[1]) + 1; ; next++) {
        const at = new RegExp(`\\s${next}[.)]\\s+(?=[A-Z])`).exec(rest)
        if (!at) break
        points.push(rest.slice(0, at.index).trim())
        rest = rest.slice(at.index + at[0].length)
      }
    }
    if (rest.trim()) points.push(rest.trim())
  }
  return points
}
